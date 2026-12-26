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

    def test_runner_timeout_no_output(self):
        p = self._probe()
        runner = self.runner_script("import time\ntime.sleep(30)\n")
        out = self.path("out.jsonl")
        r = run_cli("run", "--probes", p, "--harness", "h", "--runner", "python3 " + runner,
                    "--out", out, "--timeout", "0.3")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertFalse(os.path.exists(out))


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


class TestTrial(Base):
    def test_trial_wake_and_sleep(self):
        probes = os.path.join(ROOT, "examples", "toy", "probes.jsonl")
        runner = "python3 " + os.path.join(ROOT, "examples", "toy", "runner.py")
        old = os.path.join(ROOT, "examples", "toy", "harness_old.txt")
        new = os.path.join(ROOT, "examples", "toy", "harness_new.txt")
        for gate in ("wake", "sleep"):
            d = self.path("trial-" + gate)
            r = run_cli("trial", gate, "--probes", probes, "--runner", runner,
                        "--old", old, "--new", new, "--dir", d)
            self.assertEqual(r.returncode, 0, r.stderr)
            with open(os.path.join(d, "verdict.json")) as f:
                v = json.load(f)
            self.assertEqual(v["decision"], "admit")
            self.assertTrue(os.path.exists(os.path.join(d, "incumbent.jsonl")))
            self.assertTrue(os.path.exists(os.path.join(d, "candidate.jsonl")))


if __name__ == "__main__":
    unittest.main()
