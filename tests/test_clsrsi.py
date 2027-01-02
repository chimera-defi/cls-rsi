import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CLI = os.path.join(ROOT, "clsrsi.py")
sys.path.insert(0, ROOT)
import clsrsi  # noqa: E402


def run_cli(*args):
    return subprocess.run([sys.executable, CLI, *args], cwd=ROOT,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


class Base(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)

    def path(self, name):
        return os.path.join(self.d, name)

    def write(self, name, rows):
        p = self.path(name)
        with open(p, "w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
        return p

    def probes(self, name="probes.jsonl", rows=None):
        rows = rows or [
            {"id": "f1", "split": "failure", "source": "default"},
            {"id": "s1", "split": "solved", "source": "default"},
        ]
        return self.write(name, rows)

    def out(self, name, rows):
        return self.write(name, rows)

    def runner_script(self, body):
        p = self.path("runner.py")
        with open(p, "w") as f:
            f.write("import json, os, sys\n")
            f.write(body)
        return p


class TestMargin(Base):
    def test_margin(self):
        self.assertEqual(clsrsi.margin(0.09, 100), 3)
        self.assertEqual(clsrsi.margin(0.0, 100), 0)
        self.assertEqual(clsrsi.margin(0.25, 4), 1)


class TestWake(Base):
    def test_net_one_admits(self):
        p = self.probes()
        inc = self.out("inc.jsonl", [{"id": "f1", "pass": False}, {"id": "s1", "pass": True}])
        cand = self.out("cand.jsonl", [{"id": "f1", "pass": True}, {"id": "s1", "pass": True}])
        r = run_cli("wake", "--probes", p, "--incumbent", inc, "--candidate", cand)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["decision"], "admit")

    def test_net_zero_rejects(self):
        p = self.probes()
        inc = self.out("inc.jsonl", [{"id": "f1", "pass": False}, {"id": "s1", "pass": True}])
        cand = self.out("cand.jsonl", [{"id": "f1", "pass": False}, {"id": "s1", "pass": True}])
        r = run_cli("wake", "--probes", p, "--incumbent", inc, "--candidate", cand)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(json.loads(r.stdout)["decision"], "reject")

    def test_no_solved_is_exit_3(self):
        p = self.probes(rows=[{"id": "f1", "split": "failure"}])
        inc = self.out("inc.jsonl", [{"id": "f1", "pass": False}])
        cand = self.out("cand.jsonl", [{"id": "f1", "pass": True}])
        r = run_cli("wake", "--probes", p, "--incumbent", inc, "--candidate", cand)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(json.loads(r.stdout)["decision"], "inconclusive")

    def test_error_is_exit_3_and_never_fail(self):
        p = self.probes()
        inc = self.out("inc.jsonl", [{"id": "f1", "error": "boom"}, {"id": "s1", "pass": True}])
        cand = self.out("cand.jsonl", [{"id": "f1", "pass": True}, {"id": "s1", "pass": True}])
        r = run_cli("wake", "--probes", p, "--incumbent", inc, "--candidate", cand)
        self.assertEqual(r.returncode, 3, r.stderr)
        v = json.loads(r.stdout)
        self.assertEqual(v["decision"], "inconclusive")
        self.assertEqual(v["errors"], ["f1"])

    def test_applied_false_text_no_credit_code_counts(self):
        p = self.probes()
        inc = self.out("inc.jsonl", [{"id": "f1", "pass": False}, {"id": "s1", "pass": True}])
        cand = self.out("cand.jsonl", [
            {"id": "f1", "pass": True, "applied": False},
            {"id": "s1", "pass": True},
        ])
        rt = run_cli("wake", "--probes", p, "--incumbent", inc, "--candidate", cand)
        self.assertEqual(rt.returncode, 1, rt.stderr)
        self.assertEqual(json.loads(rt.stdout)["net"], 0)
        rc = run_cli("wake", "--kind", "code", "--probes", p, "--incumbent", inc, "--candidate", cand)
        self.assertEqual(rc.returncode, 0, rc.stderr)
        self.assertEqual(json.loads(rc.stdout)["net"], 1)

    def test_text_wake_no_scored_solved_is_exit_3(self):
        p = self.probes()
        inc = self.out("inc.jsonl", [{"id": "f1", "pass": False}, {"id": "s1", "pass": True}])
        cand = self.out("cand.jsonl", [
            {"id": "f1", "pass": True},
            {"id": "s1", "pass": True, "applied": False},
        ])
        r = run_cli("wake", "--probes", p, "--incumbent", inc, "--candidate", cand)
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(json.loads(r.stdout)["decision"], "inconclusive")

    def test_prior_dropped_rejects(self):
        prior = self.probes(name="prior.jsonl", rows=[
            {"id": "f1", "split": "failure"},
            {"id": "f2", "split": "failure"},
            {"id": "s1", "split": "solved"},
        ])
        p = self.probes(rows=[
            {"id": "f1", "split": "failure"},
            {"id": "s1", "split": "solved"},
        ])
        inc = self.out("inc.jsonl", [{"id": "f1", "pass": False}, {"id": "s1", "pass": True}])
        cand = self.out("cand.jsonl", [{"id": "f1", "pass": True}, {"id": "s1", "pass": True}])
        r = run_cli("wake", "--probes", p, "--incumbent", inc, "--candidate", cand, "--prior", prior)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(json.loads(r.stdout)["dropped"], ["f2"])

    def test_net_loss_no_failure_is_exit_1(self):
        p = self.probes(rows=[{"id": "s1", "split": "solved"}, {"id": "s2", "split": "solved"}])
        inc = self.out("inc.jsonl", [{"id": "s1", "pass": True}, {"id": "s2", "pass": True}])
        cand = self.out("cand.jsonl", [{"id": "s1", "pass": False}, {"id": "s2", "pass": True}])
        r = run_cli("wake", "--probes", p, "--incumbent", inc, "--candidate", cand)
        self.assertEqual(r.returncode, 1, r.stderr)

    def test_refactor_zero_zero_admits(self):
        p = self.probes(rows=[{"id": "s1", "split": "solved"}])
        inc = self.out("inc.jsonl", [{"id": "s1", "pass": True}])
        cand = self.out("cand.jsonl", [{"id": "s1", "pass": True}])
        r = run_cli("wake", "--kind", "refactor", "--probes", p, "--incumbent", inc, "--candidate", cand)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_refactor_three_fixed_one_broke_rejects(self):
        rows = [{"id": "s%d" % i, "split": "solved"} for i in range(1, 5)]
        p = self.probes(rows=rows)
        inc = self.out("inc.jsonl", [{"id": "s%d" % i, "pass": i == 4} for i in range(1, 5)])
        cand = self.out("cand.jsonl", [{"id": "s%d" % i, "pass": i != 4} for i in range(1, 5)])
        r = run_cli("wake", "--kind", "refactor", "--probes", p, "--incumbent", inc, "--candidate", cand)
        self.assertEqual(r.returncode, 1, r.stderr)
        v = json.loads(r.stdout)
        self.assertEqual(v["net"], 2)
        self.assertEqual(len(v["broke"]), 1)

    def _code_setup(self):
        rows = ([{"id": "f%d" % i, "split": "failure"} for i in range(50)]
                + [{"id": "s%d" % i, "split": "solved"} for i in range(50)])
        p = self.probes(rows=rows)
        inc = self.out("inc.jsonl", [{"id": "f%d" % i, "pass": False} for i in range(50)]
                       + [{"id": "s%d" % i, "pass": True} for i in range(50)])
        cand = self.out("cand.jsonl", [{"id": "f%d" % i, "pass": i < 9} for i in range(50)]
                        + [{"id": "s%d" % i, "pass": True} for i in range(50)])
        base = self.out("base.jsonl", [{"id": "f%d" % i, "pass": i < 3} for i in range(50)]
                        + [{"id": "s%d" % i, "pass": True} for i in range(50)])
        return p, inc, cand, base

    def test_code_gain_over_incumbent_admits(self):
        p, inc, cand, _ = self._code_setup()
        r = run_cli("wake", "--kind", "code", "--probes", p, "--incumbent", inc, "--candidate", cand)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertAlmostEqual(json.loads(r.stdout)["pass_gain"], 0.09)

    def test_code_gain_zero_admits(self):
        p, inc, cand, _ = self._code_setup()
        r = run_cli("wake", "--kind", "code", "--code-gain", "0",
                    "--probes", p, "--incumbent", inc, "--candidate", cand)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_code_gain_baseline_changes_verdict(self):
        p, inc, cand, base = self._code_setup()
        r = run_cli("wake", "--kind", "code", "--baseline", base,
                    "--probes", p, "--incumbent", inc, "--candidate", cand)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertAlmostEqual(json.loads(r.stdout)["pass_gain"], 0.06)


class TestSleep(Base):
    def _held(self, n, source="default"):
        return [{"id": "%s%d" % (source, i), "split": "heldout", "source": source} for i in range(n)]

    def test_one_source_margin_loss_rejects(self):
        rows = self._held(4, "a") + self._held(4, "b")
        p = self.probes(rows=rows)
        inc = self.out("inc.jsonl", [{"id": r["id"], "pass": True, "tokens": 10} for r in rows])
        cand_rows = []
        for r in rows:
            if r["source"] == "b":
                cand_rows.append({"id": r["id"], "pass": False, "tokens": 10})
            else:
                cand_rows.append({"id": r["id"], "pass": True, "tokens": 10})
        cand = self.out("cand.jsonl", cand_rows)
        r = run_cli("sleep", "--rho", "0.25", "--probes", p, "--incumbent", inc, "--candidate", cand)
        self.assertEqual(r.returncode, 1, r.stderr)
        v = json.loads(r.stdout)
        self.assertEqual(v["sources"]["b"]["margin"], 1)
        self.assertEqual(v["sources"]["b"]["net"], -4)

    def test_promote_negative_inside_margin_tokens(self):
        rows = self._held(4)
        p = self.probes(rows=rows)
        inc = self.out("inc.jsonl", [{"id": r["id"], "pass": True, "tokens": 10} for r in rows])
        cand_rows = [{"id": r["id"], "pass": i != 0, "tokens": 10} for i, r in enumerate(rows)]
        cand = self.out("cand.jsonl", cand_rows)
        r = run_cli("sleep", "--rho", "0.25", "--probes", p, "--incumbent", inc, "--candidate", cand)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["net"], -1)
        hi = [{"id": r["id"], "pass": i != 0, "tokens": 20} for i, r in enumerate(rows)]
        cand2 = self.out("cand2.jsonl", hi)
        r2 = run_cli("sleep", "--rho", "0.25", "--probes", p, "--incumbent", inc, "--candidate", cand2)
        self.assertEqual(r2.returncode, 1, r2.stderr)

    def test_unnamed_source_is_still_gated(self):
        p = self.probes(rows=self._held(1, ""))
        inc = self.out("inc.jsonl", [{"id": "0", "pass": True, "tokens": 10}])
        cand = self.out("cand.jsonl", [{"id": "0", "pass": False, "tokens": 10}])
        r = run_cli("sleep", "--rho", "0", "--probes", p, "--incumbent", inc, "--candidate", cand)
        self.assertEqual(r.returncode, 1, r.stderr)

    def test_seen_heldout_is_exit_2(self):
        rows = self._held(1)
        p = self.probes(rows=rows)
        seen = self.write("seen.jsonl", [{"id": rows[0]["id"], "split": "heldout"}])
        inc = self.out("inc.jsonl", [{"id": rows[0]["id"], "pass": True}])
        cand = self.out("cand.jsonl", [{"id": rows[0]["id"], "pass": True}])
        r = run_cli("sleep", "--rho", "0", "--probes", p, "--incumbent", inc,
                    "--candidate", cand, "--seen", seen)
        self.assertEqual(r.returncode, 2, r.stderr)

    def test_bad_rho_is_exit_2(self):
        rows = self._held(1)
        p = self.probes(rows=rows)
        inc = self.out("inc.jsonl", [{"id": rows[0]["id"], "pass": True}])
        cand = self.out("cand.jsonl", [{"id": rows[0]["id"], "pass": True}])
        r = run_cli("sleep", "--rho", "2", "--probes", p, "--incumbent", inc, "--candidate", cand)
        self.assertEqual(r.returncode, 2, r.stderr)


class TestRun(Base):
    def _probe(self):
        return self.probes(rows=[{"id": "t1", "split": "failure", "source": "default"}])

    def _runner_body(self, extra=""):
        return (
            "lines=[l for l in open(os.environ['CLSRSI_PROBES']) if l.strip()]\n"
            "out=open(os.environ['CLSRSI_OUT'],'w')\n"
            "for l in lines:\n"
            "    o=json.loads(l)\n"
            "    o['pass']=True\n"
            "    o['raw']=l.strip()\n"
            "    out.write(json.dumps(o)+'\\n')\n"
            + extra
        )

    def test_probe_file_has_no_split(self):
        p = self._probe()
        runner = self.runner_script(self._runner_body())
        out = self.path("out.jsonl")
        r = run_cli("run", "--probes", p, "--harness", "h", "--runner", "python3 " + runner, "--out", out)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(out) as f:
            raws = "".join(json.loads(l)["raw"] for l in f if l.strip())
        self.assertNotIn("split", raws)

    def test_runner_invalid_pass_preserves_output(self):
        runner = self.runner_script(
            "with open(os.environ['CLSRSI_OUT'], 'w') as f:\n"
            "    json.dump({'id': 't1', 'pass': 2}, f)\n"
        )
        out = self.out("out.jsonl", [{"id": "t1", "pass": True}])
        r = run_cli("run", "--probes", self._probe(), "--harness", "h",
                    "--runner", sys.executable + " " + runner, "--out", out)
        with open(out) as f:
            self.assertEqual(json.load(f), {"id": "t1", "pass": True})
        self.assertEqual(r.returncode, 2, r.stderr)

    def test_runner_invalid_pass_with_error_preserves_output(self):
        runner = self.runner_script(
            "with open(os.environ['CLSRSI_OUT'], 'w') as f:\n"
            "    json.dump({'id': 't1', 'error': 'timeout', 'pass': 2}, f)\n"
        )
        out = self.out("out.jsonl", [{"id": "t1", "pass": True}])
        r = run_cli("run", "--probes", self._probe(), "--harness", "h",
                    "--runner", sys.executable + " " + runner, "--out", out)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        with open(out) as f:
            self.assertEqual(json.load(f), {"id": "t1", "pass": True})

    def test_runner_skips_id_no_output(self):
        p = self._probe()
        body = ("out=open(os.environ['CLSRSI_OUT'],'w')\nout.write('')\n")
        runner = self.runner_script(body)
        out = self.path("out.jsonl")
        r = run_cli("run", "--probes", p, "--harness", "h", "--runner", "python3 " + runner, "--out", out)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertFalse(os.path.exists(out))

    def test_runner_nonzero_no_output(self):
        p = self._probe()
        runner = self.runner_script("sys.exit(7)\n")
        out = self.path("out.jsonl")
        r = run_cli("run", "--probes", p, "--harness", "h", "--runner", "python3 " + runner, "--out", out)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertFalse(os.path.exists(out))

    def test_runner_fifo_output_is_exit_2_not_a_hang(self):
        runner = self.runner_script("os.mkfifo(os.environ['CLSRSI_OUT'])\n")
        out = self.path("out.jsonl")
        r = subprocess.run([sys.executable, CLI, "run", "--probes", self._probe(), "--harness", "h",
                            "--runner", sys.executable + " " + runner, "--out", out, "--timeout", "0.2"],
                           cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=5)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertFalse(os.path.exists(out))

    def test_runner_symlinked_output_is_exit_2_not_foreign_outcomes(self):
        foreign = self.out("foreign.jsonl", [{"id": "t1", "pass": True}])
        runner = self.runner_script(
            "import os\n"
            "p = os.environ['CLSRSI_OUT']\n"
            "try:\n"
            "    os.unlink(p)\n"
            "except OSError:\n"
            "    pass\n"
            "os.symlink(%r, p)\n" % foreign)
        out = self.path("out.jsonl")
        r = run_cli("run", "--probes", self._probe(), "--harness", "h",
                    "--runner", sys.executable + " " + runner, "--out", out)
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertFalse(os.path.exists(out))

    def test_runner_timeout_no_output(self):
        p = self._probe()
        runner = self.runner_script("import time\ntime.sleep(30)\n")
        out = self.path("out.jsonl")
        r = run_cli("run", "--probes", p, "--harness", "h", "--runner", "python3 " + runner,
                    "--out", out, "--timeout", "0.3")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertFalse(os.path.exists(out))

    def test_runner_timeout_kills_descendants(self):
        import time
        p = self._probe()
        marker = self.path("marked")
        child = ("import time; time.sleep(0.5); open(%r, 'w').write('x')" % marker)
        body = ("import subprocess, time\n"
                "subprocess.Popen([sys.executable, '-c', %r])\n"
                "time.sleep(30)\n" % child)
        runner = self.runner_script(body)
        out = self.path("out.jsonl")
        r = run_cli("run", "--probes", p, "--harness", "h", "--runner", "python3 " + runner,
                    "--out", out, "--timeout", "0.2")
        self.assertEqual(r.returncode, 2, r.stderr)
        time.sleep(0.7)
        self.assertFalse(os.path.exists(marker))

    def test_timeout_kills_double_forked_escapee(self):
        import time
        p = self._probe()
        marker = self.path("escaped")
        child = ("import time; time.sleep(1); open(%r, 'w').write('x')" % marker)
        body = ("import subprocess, sys, time\n"
                "subprocess.Popen(['setsid', sys.executable, '-c', %r], start_new_session=True)\n"
                "time.sleep(30)\n" % child)
        runner = self.runner_script(body)
        out = self.path("out.jsonl")
        r = run_cli("run", "--probes", p, "--harness", "h", "--runner", "python3 " + runner,
                    "--out", out, "--timeout", "0.2")
        self.assertEqual(r.returncode, 2, r.stderr)
        time.sleep(1.4)
        self.assertFalse(os.path.exists(marker))

    def test_interrupt_while_awaiting_descendants_kills_group(self):
        import signal, time
        p = self._probe()
        marker, ran = self.path("marked"), self.path("ran")
        child = ("import time; time.sleep(1.5); open(%r, 'w').write('x')" % marker)
        body = ("import subprocess, time\n"
                "subprocess.Popen([sys.executable, '-c', %r])\n"
                "open(os.environ['CLSRSI_OUT'], 'w').write(json.dumps({'id': 't1', 'pass': True}) + '\\n')\n"
                "open(%r, 'w').write('x')\n" % (child, ran))
        runner = self.runner_script(body)
        out = self.path("out.jsonl")
        proc = subprocess.Popen([sys.executable, "-u", CLI, "run", "--probes", p, "--harness", "h",
                                 "--runner", "python3 " + runner, "--out", out],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for _ in range(150):
            if os.path.exists(ran):
                break
            time.sleep(0.02)
        self.assertTrue(os.path.exists(ran))
        time.sleep(0.1)
        proc.send_signal(signal.SIGINT)
        proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, 130)
        time.sleep(1.7)
        self.assertFalse(os.path.exists(marker))

    def test_sigterm_kills_runner_group(self):
        import signal, time
        p = self._probe()
        marker, ran = self.path("marked"), self.path("ran")
        child = ("import time; time.sleep(1.0); open(%r, 'w').write('x')" % marker)
        body = ("import subprocess, time\n"
                "subprocess.Popen([sys.executable, '-c', %r])\n"
                "open(%r, 'w').write('x')\n"
                "time.sleep(30)\n" % (child, ran))
        runner = self.runner_script(body)
        out = self.path("out.jsonl")
        proc = subprocess.Popen([sys.executable, "-u", CLI, "run", "--probes", p, "--harness", "h",
                                 "--runner", "python3 " + runner, "--out", out],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        for _ in range(150):
            if os.path.exists(ran):
                break
            time.sleep(0.02)
        self.assertTrue(os.path.exists(ran))
        proc.send_signal(signal.SIGTERM)
        proc.communicate(timeout=5)
        self.assertEqual(proc.returncode, 143)
        time.sleep(1.2)
        self.assertFalse(os.path.exists(marker))


class TestReplicate(Base):
    def test_keeps_skill_when_removal_loses(self):
        with_ = self.out("with.jsonl", [{"id": "t1", "pass": True}, {"id": "t2", "pass": True}])
        without = self.out("without.jsonl", [{"id": "t1", "pass": False}, {"id": "t2", "pass": True}])
        r = run_cli("replicate", "--with", with_, "--without", without)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_drops_skill_when_no_loss(self):
        with_ = self.out("with.jsonl", [{"id": "t1", "pass": True}])
        without = self.out("without.jsonl", [{"id": "t1", "pass": True}])
        r = run_cli("replicate", "--with", with_, "--without", without)
        self.assertEqual(r.returncode, 1, r.stderr)


    def test_no_tasks_is_exit_3(self):
        empty = self.out("empty.jsonl", [])
        r = run_cli("replicate", "--with", empty, "--without", empty)
        self.assertEqual(r.returncode, 3, r.stderr)


class TestSafeFailure(Base):
    """Anything that is not a scored comparison must never come out as an admit."""

    def pair(self, inc=None, cand=None):
        return (self.out("inc.jsonl", inc if inc is not None else [{"id": "f1", "pass": False}, {"id": "s1", "pass": True}]),
                self.out("cand.jsonl", cand if cand is not None else [{"id": "f1", "pass": True}, {"id": "s1", "pass": True}]))

    def wake(self, probes, inc, cand, *extra):
        return run_cli("wake", "--probes", probes, "--incumbent", inc, "--candidate", cand, *extra)

    def test_probe_missing_from_both_sides_is_exit_2(self):
        inc, cand = self.pair([{"id": "f1", "pass": False}], [{"id": "f1", "pass": True}])
        r = self.wake(self.probes(), inc, cand)
        self.assertEqual(r.returncode, 2)
        self.assertIn("s1", r.stderr)

    def test_empty_path_options_are_errors_not_skipped(self):
        inc, cand = self.pair()
        r = self.wake(self.probes(), inc, cand, "--prior", "")
        self.assertEqual(r.returncode, 2, r.stderr)
        r = self.wake(self.probes(), inc, cand, "--kind", "code", "--baseline", "")
        self.assertEqual(r.returncode, 2, r.stderr)
        r = self.wake(self.probes(), inc, cand, "--out", "")
        self.assertEqual(r.returncode, 2, r.stderr)

    def test_changed_prior_probe_rejects(self):
        prior = self.probes("prior.jsonl", [{"id": "f1", "split": "failure", "input": "hard"},
                                            {"id": "s1", "split": "solved"}])
        now = self.probes(rows=[{"id": "f1", "split": "failure", "input": "easy"}, {"id": "s1", "split": "solved"}])
        r = self.wake(now, *self.pair(), "--prior", prior)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(json.loads(r.stdout)["dropped"], ["f1"])

    def test_changed_prior_split_rejects(self):
        prior = self.probes("prior.jsonl", [{"id": "f1", "split": "failure", "input": "hard"},
                                            {"id": "s1", "split": "solved"}])
        now = self.probes(rows=[{"id": "f1", "split": "solved", "input": "hard"},
                                {"id": "s1", "split": "solved"}])
        inc, cand = self.pair()
        r = self.wake(now, inc, cand, "--prior", prior)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(json.loads(r.stdout)["dropped"], ["f1"])

    def test_bad_numbers_are_exit_2(self):
        inc, cand = self.pair()
        for extra in (("--rho", "0.1", "--pass-rate", "0"), ("--rho", "nan", "--pass-rate", "0.5"),
                      ("--kind", "code", "--code-gain", "nan")):
            r = self.wake(self.probes(), inc, cand, *extra)
            self.assertEqual(r.returncode, 2, extra)
            self.assertNotIn("Traceback", r.stderr)

    def test_malformed_applied_is_exit_2_in_every_gate(self):
        inc, cand = self.pair(cand=[{"id": "f1", "pass": True, "applied": "yes"}, {"id": "s1", "pass": True}])
        for kind in ("text", "code", "refactor"):
            self.assertEqual(self.wake(self.probes(), inc, cand, "--kind", kind).returncode, 2, kind)
        held = self.probes("held.jsonl", [{"id": "f1", "split": "heldout"}, {"id": "s1", "split": "heldout"}])
        r = run_cli("sleep", "--rho", "0", "--probes", held, "--incumbent", inc, "--candidate", cand)
        self.assertEqual(r.returncode, 2)

    def test_prior_input_compares_as_json(self):
        rows = lambda x: [{"id": "f1", "split": "failure", "input": x}, {"id": "s1", "split": "solved"}]
        r = self.wake(self.probes(rows=rows(True)), *self.pair(), "--prior", self.probes("prior.jsonl", rows(1)))
        self.assertEqual(r.returncode, 1, r.stderr)

    def test_extreme_numbers_never_overflow_the_verdict(self):
        strict = lambda out: json.loads(out, parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))
        probes = self.probes(rows=[{"id": "h1", "split": "heldout", "source": "x"},
                                   {"id": "h2", "split": "heldout", "source": "x"}])
        inc = self.out("hinc.jsonl", [{"id": "h1", "pass": True, "tokens": 1e308},
                                      {"id": "h2", "pass": True, "tokens": 1e308}])
        cand = self.out("hcand.jsonl", [{"id": "h1", "pass": True, "tokens": 1.5e308},
                                        {"id": "h2", "pass": False, "tokens": 1.5e308}])
        r = run_cli("sleep", "--rho", "1", "--mode", "promote", "--probes", probes,
                    "--incumbent", inc, "--candidate", cand)
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertFalse(strict(r.stdout)["tokens"]["cheaper"])
        r = self.wake(self.probes(), *self.pair(), "--rho", "0.5", "--pass-rate", "5e-324")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        r = self.wake(self.probes(), *self.pair(), "--rho", "0", "--pass-rate", "5e-324")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(strict(r.stdout)["null_gain"], 0.0)
        ids = ["h1", "h2", "h3"]
        probes = self.probes("m.jsonl", [{"id": i, "split": "heldout", "source": "x"} for i in ids])
        out = self.out("m.jsonl.out", [{"id": i, "pass": True, "tokens": 1.7976931348623157e308} for i in ids])
        r = run_cli("sleep", "--rho", "0", "--mode", "promote", "--probes", probes,
                    "--incumbent", out, "--candidate", out)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(strict(r.stdout)["tokens"]["cheaper"])

    def test_rho_and_pass_rate_go_together(self):
        for extra in (("--rho", "0.1"), ("--pass-rate", "0.8")):
            self.assertEqual(self.wake(self.probes(), *self.pair(), *extra).returncode, 2, extra)

    def test_baseline_with_unknown_task_is_exit_2(self):
        base = self.out("base.jsonl", [{"id": "f1", "pass": False}, {"id": "s1", "pass": True}, {"id": "zz", "pass": True}])
        r = self.wake(self.probes(), *self.pair(), "--kind", "code", "--baseline", base)
        self.assertEqual(r.returncode, 2)

    def test_null_gain(self):
        r = self.wake(self.probes(), *self.pair(), "--rho", "0.1", "--pass-rate", "0.8")
        self.assertAlmostEqual(json.loads(r.stdout)["null_gain"], 0.05 * (1 / 0.2 - 1 / 0.8))
        loss = [{"id": "f1", "pass": False}, {"id": "s1", "pass": False}]
        r = self.wake(self.probes(), *self.pair(cand=loss), "--rho", "0.1", "--pass-rate", "0.8")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertAlmostEqual(json.loads(r.stdout)["null_gain"], 0.05 * (1 / 0.2 - 1 / 0.8))

    def test_unscored_baseline_is_exit_2(self):
        base = self.out("base.jsonl", [{"id": "f1", "error": "timeout"}, {"id": "s1", "pass": True}])
        r = self.wake(self.probes(), *self.pair(), "--kind", "code", "--baseline", base)
        self.assertEqual(r.returncode, 2)

    def test_noise_leaves_out_unscored_attempts(self):
        a = self.out("a.jsonl", [{"id": "1", "pass": True}, {"id": "2", "pass": True}, {"id": "3", "error": "x"}])
        b = self.out("b.jsonl", [{"id": "1", "pass": True}, {"id": "2", "pass": False}, {"id": "3", "pass": True}])
        self.assertEqual(json.loads(run_cli("noise", "--a", a, "--b", b).stdout), {"rho": 0.5, "n": 2})

    def test_no_heldout_is_exit_3(self):
        r = run_cli("sleep", "--rho", "0", "--probes", self.probes(), *sum(zip(("--incumbent", "--candidate"), self.pair()), ()))
        self.assertEqual(r.returncode, 3, r.stderr)

    def test_no_scored_pairs_is_exit_3(self):
        off = [{"id": "f1", "pass": True, "applied": False}, {"id": "s1", "pass": True, "applied": False}]
        r = self.wake(self.probes(), *self.pair(cand=off), "--gmin", "0")
        self.assertEqual(r.returncode, 3, r.stderr)

    def test_empty_runner_is_exit_2(self):
        r = run_cli("run", "--probes", self.probes(), "--harness", "h", "--runner", "", "--out", self.path("o.jsonl"))
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_nonfinite_json_numbers_are_rejected_and_never_emitted(self):
        p = self.path("big.jsonl")
        with open(p, "w") as f:
            f.write('{"id": "f1", "split": "failure", "source": "default", "input": {"n": 1e9999}}\n')
        r = self.wake(p, *self.pair())
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        rows = [{"id": i, "split": "heldout"} for i in ("h1", "h2")]
        hp = self.probes("held.jsonl", rows)
        huge = self.out("huge.jsonl", [{"id": r["id"], "pass": True, "tokens": 1e308} for r in rows])
        r = run_cli("sleep", "--rho", "0", "--probes", hp, "--incumbent", huge, "--candidate", huge)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("Infinity", r.stdout)
        self.assertEqual(json.loads(r.stdout)["tokens"]["incumbent"], 1e308)

    def test_tokens_out_of_range_is_exit_2_not_a_traceback(self):
        inc = self.out("inc.jsonl", [{"id": "f1", "pass": False, "tokens": 10 ** 400},
                                     {"id": "s1", "pass": True}])
        r = self.wake(self.probes(), inc, self.out("cand.jsonl", [{"id": "f1", "pass": True}, {"id": "s1", "pass": True}]))
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertNotIn("Traceback", r.stderr)

    def test_closed_stdout_is_not_an_admit(self):
        inc, cand = self.pair()
        rd, wr = os.pipe()
        os.close(rd)
        try:
            p = subprocess.run([sys.executable, "-u", CLI, "wake", "--probes", self.probes(), "--incumbent", inc,
                                "--candidate", cand], stdout=wr, stderr=subprocess.PIPE)
        finally:
            os.close(wr)
        self.assertNotEqual(p.returncode, 0)


class TestAtomicWrite(Base):
    def test_writes_through_symlink_in_target_directory(self):
        os.mkdir(self.path("real"))
        os.mkdir(self.path("links"))
        target = self.path("real/verdict.json")
        with open(target, "w") as f:
            f.write("old")
        os.chmod(target, 0o640)
        link = self.path("links/verdict.json")
        os.symlink(target, link)
        seen = []
        orig = tempfile.mkstemp

        def spy(*a, **kw):
            seen.append(kw.get("dir"))
            return orig(*a, **kw)

        tempfile.mkstemp = spy
        try:
            clsrsi.atomic_write(link, "new")
        finally:
            tempfile.mkstemp = orig
        self.assertEqual(seen, [self.path("real")])
        self.assertTrue(os.path.islink(link))
        with open(target) as f:
            self.assertEqual(f.read(), "new")
        self.assertEqual(os.stat(target).st_mode & 0o7777, 0o640)

    def test_keeps_read_only_and_sticky_without_setuid(self):
        p = self.path("v.json")
        with open(p, "w") as f:
            f.write("old")
        os.chmod(p, 0o400)
        clsrsi.atomic_write(p, "new")
        self.assertEqual(os.stat(p).st_mode & 0o7777, 0o400)
        os.chmod(p, 0o5640)
        clsrsi.atomic_write(p, "newer")
        self.assertEqual(os.stat(p).st_mode & 0o7777, 0o1640)


class TestExample(Base):
    def test_deadline_example(self):
        ex = os.path.join(ROOT, "examples", "deadline")
        want = {("broad", "wake"): (1, 3, 3), ("broad", "sleep"): (1, 2, 5),
                ("narrow", "wake"): (0, 3, 0), ("narrow", "sleep"): (0, 2, 0)}
        for (edit, gate), (code, fixed, broke) in want.items():
            d = self.path(edit + gate)
            r = run_cli("trial", gate, "--probes", os.path.join(ex, "probes.jsonl"), "--dir", d,
                        "--runner", "python3 " + os.path.join(ex, "runner.py"),
                        "--old", os.path.join(ex, "old.txt"), "--new", os.path.join(ex, edit + ".txt"))
            self.assertEqual(r.returncode, code, r.stderr)
            v = json.loads(r.stdout)
            self.assertEqual((len(v["fixed"]), len(v["broke"])), (fixed, broke), (edit, gate))
            with open(os.path.join(d, "incumbent.jsonl")) as f:
                ran = {json.loads(line)["id"][0] for line in f}
            self.assertEqual(ran, {"f", "s"} if gate == "wake" else {"h", "m"})

    def test_trial_out_also_writes_the_verdict_there(self):
        ex = os.path.join(ROOT, "examples", "deadline")
        d, out = self.path("tout"), self.path("custom.json")
        r = run_cli("trial", "wake", "--probes", os.path.join(ex, "probes.jsonl"), "--dir", d,
                    "--runner", "python3 " + os.path.join(ex, "runner.py"),
                    "--old", os.path.join(ex, "old.txt"), "--new", os.path.join(ex, "narrow.txt"),
                    "--out", out)
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(out) as f:
            verdict = json.load(f)
        self.assertEqual(verdict["decision"], "admit")
        with open(os.path.join(d, "verdict.json")) as f:
            self.assertEqual(json.load(f), verdict)


if __name__ == "__main__":
    unittest.main()
