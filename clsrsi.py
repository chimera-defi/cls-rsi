#!/usr/bin/env python3
"""clsrsi: decide whether a self-improvement loop may keep a harness edit."""
import argparse
import errno
import hashlib
import json
import math
import os
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import time

try:
    import ctypes
    libc = ctypes.CDLL("libc.so.6", use_errno=True)
except OSError:
    libc = None

SPLITS = ("failure", "solved", "heldout")

class CliError(Exception):
    pass

def _terminated(signum, frame):
    raise SystemExit(128 + signum)

def _pairs(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise CliError("duplicate key: %s" % k)
        d[k] = v
    return d

def _const(x):
    raise CliError("NaN is not allowed")

def _float(s):
    f = float(s)
    if not math.isfinite(f):
        raise CliError("number out of range")
    return f

def loads(s):
    return json.loads(s, object_pairs_hook=_pairs, parse_constant=_const, parse_float=_float)

def load_jsonl(path):
    try:
        with open(path, encoding="utf-8") as f:
            return _jsonl_recs(f, path)
    except OSError as e:
        raise CliError(str(e))

def load_jsonl_fd(fd, path):
    with os.fdopen(fd, "r", encoding="utf-8") as f:
        return _jsonl_recs(f, path)

def _jsonl_recs(f, path):
    out = []
    for n, line in enumerate(f, 1):
        if not line.strip():
            continue
        try:
            out.append(loads(line))
        except CliError:
            raise
        except Exception as e:
            raise CliError("%s:%d: %s" % (path, n, e))
    return out

def as_bool(v, what):
    if isinstance(v, bool):
        return v
    if isinstance(v, int) and v in (0, 1):
        return bool(v)
    raise CliError("%s must be true/false/1/0" % what)

def load_probes(path):
    out, seen = [], set()
    for r in load_jsonl(path):
        if not isinstance(r, dict) or not isinstance(r.get("id"), str) or not r["id"]:
            raise CliError("%s: probe id" % path)
        if r["id"] in seen:
            raise CliError("%s: duplicate probe id %s" % (path, r["id"]))
        seen.add(r["id"])
        if r.get("split") not in SPLITS:
            raise CliError("%s: bad split %r" % (path, r.get("split")))
        if not isinstance(r.get("source", "default"), str):
            raise CliError("%s: source must be a string" % path)
        out.append({"id": r["id"], "split": r["split"], "source": r.get("source", "default"),
                    "input": r.get("input")})
    return out

def index_outcomes(recs, path):
    idx = {}
    for o in recs:
        if not isinstance(o, dict) or not isinstance(o.get("id"), str) or not o["id"]:
            raise CliError("%s: outcome id" % path)
        rep = o.get("rep", 0)
        if isinstance(rep, bool) or not isinstance(rep, int):
            raise CliError("%s: rep must be an int" % path)
        if (o["id"], rep) in idx:
            raise CliError("%s: duplicate outcome %s#%d" % (path, o["id"], rep))
        validate_outcome(o)
        idx[(o["id"], rep)] = o
    return idx

def validate_outcome(o):
    outcome_pass(o)
    outcome_tokens(o)
    as_bool(o.get("applied", True), "applied")

def outcome_pass(o):
    if "error" in o:
        if "pass" in o:
            as_bool(o["pass"], "pass")
        return None
    if "pass" not in o:
        raise CliError("outcome %s missing pass" % o.get("id"))
    return as_bool(o["pass"], "pass")

def outcome_tokens(o):
    t = o.get("tokens")
    if t is None:
        return None
    if isinstance(t, bool) or not isinstance(t, (int, float)):
        raise CliError("tokens must be a number")
    try:
        f = float(t)
    except OverflowError:
        raise CliError("tokens out of range")
    if not math.isfinite(f) or f < 0:
        raise CliError("tokens must be a finite non-negative number")
    return f

def pairs_for(probes, inc, cand, splits):
    pids = {p["id"] for p in probes}
    for idx in (inc, cand):
        for oid, _ in idx:
            if oid not in pids:
                raise CliError("outcome id %s not in probe file" % oid)
    out = []
    for p in probes:
        if p["split"] not in splits:
            continue
        ri = sorted(r for (i, r) in inc if i == p["id"])
        rc = sorted(r for (i, r) in cand if i == p["id"])
        if not ri and not rc:
            raise CliError("no outcome for %s" % p["id"])
        if ri != rc:
            raise CliError("keys differ for %s" % p["id"])
        out += [(p, inc[(p["id"], r)], cand[(p["id"], r)]) for r in ri]
    return out

def fmt(pairs):
    multi = len({i.get("rep", 0) for _, i, _ in pairs}) > 1
    return lambda items: [("%s#%d" % (i, r)) if multi else i for i, r in items]

def evaluate(pairs, use):
    fixed, broke, errors, n = [], [], [], 0
    for p, i, c in pairs:
        ip, cp = outcome_pass(i), outcome_pass(c)
        if ip is None or cp is None:
            errors.append(p["id"])
            continue
        if not use(p, i, c):
            continue
        n += 1
        if not ip and cp:
            fixed.append((p["id"], i.get("rep", 0)))
        elif ip and not cp:
            broke.append((p["id"], i.get("rep", 0)))
    return fixed, broke, errors, n

def canon(x):
    return json.dumps(x, sort_keys=True)  # in Python 1 == True == 1.0; as JSON they differ

def sha(path):
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for b in iter(lambda: f.read(65536), b""):
                h.update(b)
    except OSError as e:
        raise CliError(str(e))
    return h.hexdigest()

def atomic_write(path, text):
    target = os.path.realpath(path)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(target) or ".")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        try:
            mode = (os.stat(target).st_mode & 0o1777 & ~0o022) | 0o400
        except OSError:
            u = os.umask(0)
            os.umask(u)
            mode = (0o666 & ~u & ~0o022) | 0o400
        if mode is not None:
            try:
                os.chmod(tmp, mode)
            except OSError:
                pass
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise

def margin(rho, n):
    return math.ceil(math.sqrt(rho * n) - 1e-9)

def mean_tokens(tokens):
    n = len(tokens)
    try:
        mean = math.fsum(t / n for t in tokens)
    except OverflowError:
        top = max(tokens)
        mean = 0.0 if top == 0 else top * (math.fsum(t / top for t in tokens) / n)
    if not math.isfinite(mean):
        raise CliError("tokens out of range")
    return mean

def emit(v, out):
    line = json.dumps(v, sort_keys=True, allow_nan=False)
    code = {"admit": 0, "reject": 1, "inconclusive": 3}[v["decision"]]
    if out is not None:
        atomic_write(out, line + "\n")
    sys.stdout.write(line + "\n")
    return code

def do_run(probes_path, harness, runner, out, splits, reps, timeout):
    probes = load_probes(probes_path)
    if libc is not None:
        try:
            libc.prctl(36, 1, 0, 0, 0)
        except Exception:
            pass
    if timeout is not None and (isinstance(timeout, bool) or not math.isfinite(timeout) or timeout <= 0):
        raise CliError("timeout must be a finite positive number")
    bad = set(splits or ()) - set(SPLITS)
    if bad:
        raise CliError("unknown split: %s" % ",".join(sorted(bad)))
    tasks = [p for p in probes if not splits or p["split"] in splits]
    if reps < 1:
        raise CliError("--reps must be >= 1")
    merged = []
    with tempfile.TemporaryDirectory() as td:
        pfile = os.path.join(td, "probes.jsonl")
        with open(pfile, "w") as f:
            for p in tasks:
                f.write(json.dumps({"id": p["id"], "source": p["source"], "input": p.get("input")}) + "\n")
        want = {p["id"] for p in tasks}
        for r in range(reps):
            ofile = os.path.join(td, "out%d.jsonl" % r)
            if os.path.lexists(ofile):
                raise CliError("runner output already exists")
            env = dict(os.environ, CLSRSI_HARNESS=harness, CLSRSI_PROBES=pfile, CLSRSI_OUT=ofile)
            parts = shlex.split(runner)
            if not parts:
                raise CliError("empty runner")
            try:
                so = tempfile.TemporaryFile()
                se = tempfile.TemporaryFile()
            except OSError as e:
                raise CliError("runner failed: %s" % e)
            try:
                cp = subprocess.Popen(parts, env=env, stdin=subprocess.DEVNULL,
                                      stdout=so, stderr=se,
                                      start_new_session=True)
            except OSError as e:
                so.close(); se.close()
                raise CliError("runner failed: %s" % e)

            try:
                session = os.getsid(cp.pid)
            except OSError:
                session = cp.pid

            def _stat_of(pid):
                try:
                    with open("/proc/%d/stat" % pid, "rb") as f:
                        stat = f.read()
                except OSError:
                    return None
                try:
                    rest = stat[stat.rindex(b")") + 2:].split()
                    return int(rest[1]), int(rest[2]), int(rest[3]), rest[19]
                except (ValueError, IndexError):
                    return None

            def group_pids():
                pids, front = {cp.pid}, [cp.pid]
                snaps = {cp.pid: _stat_of(cp.pid)}
                while front:
                    nxt = []
                    for ent in os.listdir("/proc"):
                        if not ent.isdigit():
                            continue
                        pid = int(ent)
                        if pid in pids:
                            continue
                        s = _stat_of(pid)
                        if s is None:
                            continue
                        ppid, pgid, sid, _ = s
                        if ppid in front or ppid == os.getpid() or pgid == cp.pid or sid == session:
                            pids.add(pid)
                            snaps[pid] = s
                            nxt.append(pid)
                    front = nxt
                return snaps

            def kill_group():
                snaps = group_pids()
                for pid, s in snaps.items():
                    if s is None:
                        continue
                    now = _stat_of(pid)
                    if now is None or now[3] != s[3]:
                        continue
                    try:
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass
                try:
                    os.killpg(cp.pid, signal.SIGKILL)
                except OSError:
                    try:
                        cp.kill()
                    except OSError:
                        pass

            old_term = signal.signal(signal.SIGTERM, _terminated)
            deadline = None if timeout is None else time.monotonic() + timeout
            try:
                remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
                try:
                    cp.wait(timeout=remaining)
                except subprocess.TimeoutExpired:
                    raise CliError("runner timed out")
                except OverflowError:
                    raise CliError("timeout out of range")
                group_deadline = time.monotonic() + (60.0 if timeout is None else 5.0)
                while True:
                    try:
                        os.killpg(cp.pid, 0)
                    except OSError:
                        kill_group()
                        break
                    if time.monotonic() >= group_deadline:
                        kill_group()
                        cp.wait()
                        break
                    time.sleep(0.05)
            except BaseException:
                kill_group()
                cp.wait()
                raise
            finally:
                signal.signal(signal.SIGTERM, old_term)
                so.close(); se.close()
            if cp.returncode != 0:
                raise CliError("runner exited %d" % cp.returncode)
            try:
                st0 = os.lstat(ofile)
            except OSError as e:
                raise CliError("runner wrote no output" if e.errno == errno.ENOENT
                              else "runner output is not a regular file")
            if not stat.S_ISREG(st0.st_mode):
                raise CliError("runner output is not a regular file")
            try:
                fd = os.open(ofile, os.O_RDONLY | os.O_NOFOLLOW)
            except OSError as e:
                raise CliError("runner wrote no output" if e.errno == errno.ENOENT
                              else "runner output is not a regular file")
            try:
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode):
                    os.close(fd)
                    raise CliError("runner output is not a regular file")
                recs = load_jsonl_fd(fd, ofile)
            except CliError:
                raise
            except BaseException:
                try:
                    os.close(fd)
                except OSError:
                    pass
                raise
            got = set()
            for o in recs:
                if not isinstance(o, dict) or not isinstance(o.get("id"), str):
                    raise CliError("runner output: bad id")
                if o["id"] not in want:
                    raise CliError("runner output: unknown id %s" % o["id"])
                if o["id"] in got:
                    raise CliError("runner output: duplicate id %s" % o["id"])
                validate_outcome(o)
                rep = o.get("rep", 0)
                if isinstance(rep, bool) or not isinstance(rep, int):
                    raise CliError("runner output: rep must be an int")
                got.add(o["id"])
                o["rep"] = r
                merged.append(o)
            if want - got:
                raise CliError("runner skipped id(s): %s" % ",".join(sorted(want - got)))
    atomic_write(out, "".join(json.dumps(o) + "\n" for o in merged))
    return 0

def cmd_run(a):
    return do_run(a.probes, a.harness, a.runner, a.out, a.split, a.reps, a.timeout)

def _code_gain(pids, baseline, pairs, use):
    keys = [(p["id"], i.get("rep", 0)) for p, i, c in pairs if use(p, i, c)]
    cp = sum(1 for p, i, c in pairs if use(p, i, c) and outcome_pass(c))
    if baseline is not None:
        base = index_outcomes(load_jsonl(baseline), baseline)
        extra = {i for i, _ in base} - pids
        if extra:
            raise CliError("outcome id %s not in probe file" % min(extra))
        bp = 0
        for k in keys:
            if k not in base:
                raise CliError("baseline missing %s#%d" % k)
            passed = outcome_pass(base[k])
            if passed is None:
                raise CliError("baseline has an unscored attempt: %s#%d" % k)
            bp += passed
    else:
        bp = sum(1 for p, i, c in pairs if use(p, i, c) and outcome_pass(i))
    return (cp - bp) / len(keys) if keys else 0.0

def cmd_wake(a):
    if not math.isfinite(a.code_gain):
        raise CliError("code gain must be a number")
    if (a.rho is None) != (a.pass_rate is None):
        raise CliError("--rho and --pass-rate go together")
    if a.rho is not None and not 0 <= a.rho <= 1:
        raise CliError("rho must be in [0, 1]")
    if a.pass_rate is not None and not 0 < a.pass_rate < 1:
        raise CliError("pass rate must be between 0 and 1")
    probes = load_probes(a.probes)
    inc = index_outcomes(load_jsonl(a.incumbent), a.incumbent)
    cand = index_outcomes(load_jsonl(a.candidate), a.candidate)
    pairs = pairs_for(probes, inc, cand, ("failure", "solved"))
    fid = fmt(pairs)
    use = (lambda p, i, c: as_bool(c.get("applied", True), "applied")) if a.kind == "text" \
        else (lambda p, i, c: True)
    fixed, broke, errors, n = evaluate(pairs, use)
    net = len(fixed) - len(broke)
    n_fail = sum(1 for p, i, c in pairs if p["split"] == "failure")
    n_solv = sum(1 for p, i, c in pairs if p["split"] == "solved")
    scored_solv = sum(1 for p, i, c in pairs
                      if p["split"] == "solved" and outcome_pass(i) is not None
                      and outcome_pass(c) is not None and use(p, i, c))
    v = {"clsrsi": 1, "gate": "wake", "kind": a.kind, "gmin": a.gmin, "code_gain": a.code_gain,
         "fixed": fid(fixed), "broke": fid(broke), "net": net, "n": n,
         "negative_flip_rate": (len(broke) / n) if n else 0.0,
         "inputs": {"probes": sha(a.probes), "incumbent": sha(a.incumbent), "candidate": sha(a.candidate)}}
    if a.rho is not None and a.pass_rate is not None:
        ng = 0.0 if a.rho == 0 else (a.rho / 2) * (n_fail / (1 - a.pass_rate) - n_solv / a.pass_rate)
        if not math.isfinite(ng):
            raise CliError("pass rate out of range for null_gain")
        v["null_gain"] = ng
    dropped = []
    if a.prior is not None:
        cur = {p["id"]: p for p in probes if p["split"] in ("failure", "solved")}
        dropped = [p["id"] for p in load_probes(a.prior) if p["split"] in ("failure", "solved")
                   and (p["id"] not in cur or cur[p["id"]]["split"] != p["split"]
                        or canon(cur[p["id"]]["input"]) != canon(p["input"]))]
    if dropped:
        v.update(decision="reject", reason="prior probes dropped or changed: %s" % ",".join(dropped), dropped=dropped)
    elif errors:
        v.update(decision="inconclusive", reason="errored tasks: %s" % ",".join(errors), errors=errors)
    elif n == 0:
        v.update(decision="inconclusive", reason="no scored pairs")
    elif net < 0:
        v.update(decision="reject", reason="net %d below zero" % net)
    elif scored_solv == 0:
        v.update(decision="inconclusive", reason="no solved tasks")
    elif a.kind in ("text", "code") and n_fail == 0:
        v.update(decision="inconclusive", reason="no failure tasks")
    elif a.kind == "refactor":
        v.update(decision="reject" if broke else "admit",
                 reason=("refactor broke %d task(s)" % len(broke)) if broke else "refactor breaks nothing")
    else:
        ok = net >= a.gmin
        reason = "net %d vs gmin %d" % (net, a.gmin)
        if ok and a.kind == "code":
            gain = _code_gain({p["id"] for p in probes}, a.baseline, pairs, use)
            v["pass_gain"] = gain
            if gain < a.code_gain:
                ok, reason = False, "pass gain %.4f below %.4f" % (gain, a.code_gain)
        v.update(decision="admit" if ok else "reject", reason=reason)
    return emit(v, a.out)

def noise(a_path, b_path):
    x = index_outcomes(load_jsonl(a_path), a_path)
    y = index_outcomes(load_jsonl(b_path), b_path)
    if set(x) != set(y):
        raise CliError("runs cover different tasks")
    both = [(outcome_pass(x[k]), outcome_pass(y[k])) for k in x]
    both = [(p, q) for p, q in both if p is not None and q is not None]
    if not both:
        raise CliError("no task was scored in both runs")
    return sum(p != q for p, q in both) / len(both), len(both)

def cmd_noise(a):
    rho, n = noise(a.a, a.b)
    sys.stdout.write(json.dumps({"rho": rho, "n": n}) + "\n")
    return 0

def cmd_sleep(a):
    if not (0 <= a.rho <= 1):
        raise CliError("rho must be in [0, 1]")
    probes = load_probes(a.probes)
    inc = index_outcomes(load_jsonl(a.incumbent), a.incumbent)
    cand = index_outcomes(load_jsonl(a.candidate), a.candidate)
    seen = set()
    for s in a.seen or ():
        seen |= {p["id"] for p in load_probes(s)}
    bad = [p["id"] for p in probes if p["split"] == "heldout" and p["id"] in seen]
    if bad:
        raise CliError("held-out ids also seen: %s" % ",".join(sorted(bad)))
    pairs = pairs_for(probes, inc, cand, ("heldout",))
    fid = fmt(pairs)
    fixed, broke, errors, n = evaluate(pairs, lambda p, i, c: True)
    net = len(fixed) - len(broke)
    srcs, itok, ctok = {}, [], []
    for p, i, c in pairs:
        ip, cp = outcome_pass(i), outcome_pass(c)
        if ip is None or cp is None:
            continue
        d = srcs.setdefault(p["source"], {"fixed": 0, "broke": 0, "n": 0})
        d["n"] += 1
        if not ip and cp:
            d["fixed"] += 1
        elif ip and not cp:
            d["broke"] += 1
        itok.append(outcome_tokens(i))
        ctok.append(outcome_tokens(c))
    sources, rejected = {}, None
    for s, d in srcs.items():
        net_c, m = d["fixed"] - d["broke"], margin(a.rho, d["n"])
        sources[s] = {"fixed": d["fixed"], "broke": d["broke"], "net": net_c, "n": d["n"], "margin": m}
        if net_c < -m and rejected is None:
            rejected = s
    complete = bool(itok) and all(t is not None for t in itok + ctok)
    if complete:
        inc_mean, cand_mean = mean_tokens(itok), mean_tokens(ctok)
        cheaper = cand_mean <= inc_mean
    else:
        inc_mean = cand_mean = None
        cheaper = False
    v = {"clsrsi": 1, "gate": "sleep", "mode": a.mode, "rho": a.rho, "net": net, "n": n,
         "negative_flip_rate": (len(broke) / n) if n else 0.0, "sources": sources,
         "fixed": fid(fixed), "broke": fid(broke),
         "tokens": {"complete": complete, "cheaper": cheaper,
                    "incumbent": inc_mean,
                    "candidate": cand_mean},
         "inputs": {"probes": sha(a.probes), "incumbent": sha(a.incumbent), "candidate": sha(a.candidate)}}
    if errors:
        v.update(decision="inconclusive", reason="errored tasks: %s" % ",".join(errors), errors=errors)
    elif not pairs:
        v.update(decision="inconclusive", reason="no held-out tasks")
    elif rejected is not None:
        v.update(decision="reject", reason="source %r net %d below margin %d"
                 % (rejected, sources[rejected]["net"], -sources[rejected]["margin"]))
    else:
        if a.mode == "promote":
            ok = net >= 0 or cheaper
        elif a.mode == "add":
            ok = net >= 1 or (net >= 0 and cheaper)
        else:
            ok = net >= 0
        v.update(decision="admit" if ok else "reject",
                 reason="%s net %d%s" % (a.mode, net, "" if complete else " (tokens incomplete)"))
    return emit(v, a.out)

def cmd_replicate(a):
    w = index_outcomes(load_jsonl(a.with_), a.with_)
    wo = index_outcomes(load_jsonl(a.without), a.without)
    if set(w) != set(wo):
        raise CliError("keys differ between --with and --without")
    fid = fmt([(None, w[k], None) for k in w])
    fixed, broke, errors = [], [], []
    for k in w:
        wp, op = outcome_pass(w[k]), outcome_pass(wo[k])
        if wp is None or op is None:
            errors.append(k[0])
        elif wp and not op:
            fixed.append(k)
        elif op and not wp:
            broke.append(k)
    net = len(fixed) - len(broke)
    v = {"clsrsi": 1, "gate": "replicate", "net": net, "n": len(w),
         "fixed": fid(fixed), "broke": fid(broke),
         "inputs": {"with": sha(a.with_), "without": sha(a.without)}}
    if errors:
        v.update(decision="inconclusive", reason="errored tasks: %s" % ",".join(errors), errors=errors)
    elif not w:
        v.update(decision="inconclusive", reason="no tasks")
    else:
        v.update(decision="admit" if net >= 1 else "reject",
                 reason="removing the skill loses net %d" % net)
    return emit(v, a.out)

def cmd_trial(a):
    if a.rho is not None and not (0 <= a.rho <= 1):
        raise CliError("rho must be in [0, 1]")
    os.makedirs(a.dir, exist_ok=True)
    incp, candp = os.path.join(a.dir, "incumbent.jsonl"), os.path.join(a.dir, "candidate.jsonl")
    verdp = os.path.join(a.dir, "verdict.json")
    splits = ("failure", "solved") if a.gate == "wake" else ("heldout",)
    do_run(a.probes, a.old, a.runner, incp, splits, a.reps, a.timeout)
    do_run(a.probes, a.new, a.runner, candp, splits, a.reps, a.timeout)
    if a.gate == "wake":
        code = cmd_wake(argparse.Namespace(probes=a.probes, incumbent=incp, candidate=candp, kind=a.kind,
                                           baseline=a.baseline, gmin=a.gmin, code_gain=a.code_gain,
                                           prior=a.prior, rho=a.rho, pass_rate=a.pass_rate, out=verdp))
    else:
        rho = a.rho
        if rho is None:
            incp2 = os.path.join(a.dir, "incumbent2.jsonl")
            do_run(a.probes, a.old, a.runner, incp2, splits, a.reps, a.timeout)
            try:
                rho = noise(incp, incp2)[0]
            except CliError:
                rho = 0.0
        code = cmd_sleep(argparse.Namespace(probes=a.probes, incumbent=incp, candidate=candp, rho=rho,
                                            mode=a.mode, seen=a.seen, out=verdp))
    if a.out is not None:
        with open(verdp, encoding="utf-8") as f:
            text = f.read()
        atomic_write(a.out, text)
    return code

def _gate_args(p):
    p.add_argument("--kind", choices=("text", "code", "refactor"), default="text")
    p.add_argument("--baseline")
    p.add_argument("--gmin", type=int, default=1)
    p.add_argument("--code-gain", dest="code_gain", type=float, default=0.08)
    p.add_argument("--prior")
    p.add_argument("--rho", type=float)
    p.add_argument("--pass-rate", dest="pass_rate", type=float)
    p.add_argument("--out")

def parse(argv=None):
    p = argparse.ArgumentParser(prog="clsrsi")
    sub = p.add_subparsers(dest="cmd", required=True)

    def sp(name, *req):
        q = sub.add_parser(name)
        for x in req:
            q.add_argument("--" + x, required=True)
        return q

    r = sp("run", "probes", "harness", "runner", "out")
    r.add_argument("--split", action="append")
    r.add_argument("--reps", type=int, default=1)
    r.add_argument("--timeout", type=float)
    r.set_defaults(func=cmd_run)

    w = sp("wake", "probes", "incumbent", "candidate")
    _gate_args(w)
    w.set_defaults(func=cmd_wake)

    n = sp("noise", "a", "b")
    n.set_defaults(func=cmd_noise)

    s = sp("sleep", "probes", "incumbent", "candidate")
    s.add_argument("--rho", type=float, required=True)
    s.add_argument("--mode", choices=("promote", "add", "edit"), default="promote")
    s.add_argument("--seen", action="append")
    s.add_argument("--out")
    s.set_defaults(func=cmd_sleep)

    rep = sp("replicate", "without")
    rep.add_argument("--with", dest="with_", required=True)
    rep.add_argument("--out")
    rep.set_defaults(func=cmd_replicate)

    t = sp("trial", "probes", "runner", "old", "new", "dir")
    t.add_argument("gate", choices=("wake", "sleep"))
    t.add_argument("--reps", type=int, default=1)
    t.add_argument("--timeout", type=float)
    _gate_args(t)
    t.add_argument("--mode", choices=("promote", "add", "edit"), default="promote")
    t.add_argument("--seen", action="append")
    t.set_defaults(func=cmd_trial)

    return p.parse_args(argv)

def main(argv=None):
    a = parse(argv)
    try:
        return a.func(a)
    except KeyboardInterrupt:
        return 130
    except (CliError, OSError, ValueError, OverflowError) as e:
        sys.stderr.write("clsrsi: %s\n" % e)
        return 2

if __name__ == "__main__":
    sys.exit(main())
