# clsrsi contract

`clsrsi` decides whether a self-improvement loop may keep an edit to its harness (prompt, skill, rule or code). It compares the
current harness (incumbent) and the edited one (candidate) task by task, and counts what the edit broke as well as what it fixed.
The gates follow section 3 of CLS-RSI (arXiv 2612.35114). This is an independent implementation, not the authors' code.

Python 3.10+, standard library only, one module `clsrsi.py`, tests with `unittest`.

Beyond the paper: `--prior` (an edit may not delete or rewrite the tasks that judge it), `--kind refactor`, and a settable `--code-gain`.

## Files

**Probe set** (JSON Lines), one task per line:
`{"id": "t1", "split": "failure", "source": "default", "input": <anything>}`
- `split`: `failure` (the incumbent recently failed it), `solved` (the incumbent recently passed it), `heldout` (chosen without looking at
  the incumbent's result, and never shown to whatever writes the edits).
- `source` is optional (default `"default"`). Ids are unique in the file. `input` belongs to the runner; clsrsi never reads it.

**Runner**: any command. clsrsi runs it without a shell (`shlex.split`) with three environment variables:
- `CLSRSI_HARNESS`: the harness to use, passed through as given (a path, a git ref, a config name)
- `CLSRSI_PROBES`: a probe file holding only the tasks to run, with `split` removed so the runner cannot tell which gate it is in
- `CLSRSI_OUT`: where to write outcomes

**Outcomes** (JSON Lines), one per task attempt:
`{"id": "t1", "pass": true, "rep": 0, "applied": true, "tokens": 1234}`
- `pass` is true/false or 1/0. `rep` (default 0) numbers repeated attempts. `tokens` is optional.
- `applied` (default true) is read from the candidate only: false means the edit was not loaded on this task, so a text edit gets neither credit nor blame.
- A task that could not be scored (timeout, API error) is written as `{"id": "t1", "error": "..."}`. It is never counted as a fail.

**Verdict** (one JSON object, on stdout and to `--out FILE`):
`{"clsrsi": 1, "gate": "wake", "decision": "admit", "reason": "...", "fixed": [ids], "broke": [ids], "net": 2, "n": 16,
"negative_flip_rate": 0.06, "inputs": {"probes": sha256, "incumbent": sha256, "candidate": sha256}, ...gate fields}`
`negative_flip_rate` is `broke / n`.

Exit codes: 0 admit, 1 reject, 2 usage or malformed input, 3 inconclusive. A caller keeps an edit only on 0.

## Commands

`clsrsi run --probes P --harness H --runner CMD --out O [--split S ...] [--reps N] [--timeout SEC]`
runs the runner once per rep and writes merged outcomes. Runner non-zero exit, timeout, an unknown id, or a missing id is an error (exit 2), and
`O` is not written. Writes are atomic.

`clsrsi wake --probes P --incumbent O --candidate O [--kind text|code|refactor] [--baseline O] [--gmin 1] [--code-gain 0.08] [--prior P0]`
uses only `failure` and `solved` tasks.
- fixed = incumbent fail and candidate pass; broke = incumbent pass and candidate fail. Admit when `fixed - broke >= gmin`.
- `--kind text` (default) counts only pairs with `applied` true. `--kind code` counts every pair and must also raise the pass rate by at least
  `--code-gain` over `--baseline` (the text-only candidate's outcomes), or over the incumbent when there is no baseline. The 0.08 default is the
  paper's, for small noisy probe sets; use 0 when the runner is deterministic.
- `--kind refactor` is for an edit that claims no fix (a cleanup, a shorter rule). It counts every pair and is admitted when it breaks nothing
  (`broke` empty). It needs `solved` tasks but no `failure` tasks.
- `--prior P0` is the probe file from before the edit. An edit may add probes, not remove or rewrite them: any `failure` or `solved` id in P0
  that is missing from P, or has a different `input` there, is a reject, listed in `dropped`. Without this an edit can pass by deleting the cases it breaks.
- More broken than fixed is always a reject, even when a split is missing.
- Otherwise inconclusive when no pair was scored (for example, a text edit that was `applied` nowhere).
- Otherwise inconclusive when there is no `solved` task (nothing can be seen to break) or, for text and code, no `failure` task.
- With `--rho R`, also report `null_gain`, the net gain an edit with no effect is expected to show because probes were picked by the incumbent's
  results: `(R/2) * (n_failure/(1-p) - n_solved/p)`, where `--pass-rate p` is the incumbent's overall pass rate. Reported, not gated. Needs both options.

`clsrsi noise --a O --b O` prints `{"rho": disagreements/n, "n": n}` from two runs of one unchanged harness. Attempts not scored in both runs are left out;
if none is left it is exit 2.

`clsrsi sleep --probes P --incumbent O --candidate O --rho R [--mode promote|add|edit] [--seen P2 ...]`
uses only `heldout` tasks and counts every pair, applied or not, because an always-on rule acts on every task.
- Per source c with n pairs: `net_c >= -ceil(sqrt(R * n))`. One source failing rejects, whatever the total.
- And: `promote` (default; move a rule into the always-on core) needs total net >= 0 or mean tokens no higher. `add` (adds a skill or
  code) needs net >= 1, or net >= 0 and mean tokens no higher. `edit` needs net >= 0.
- A token comparison needs `tokens` on every counted pair on both sides; otherwise it counts as "not cheaper" and the verdict says so.
- `--seen` names probe files already used by a wake gate or shown to the edit writer. Any held-out id found there is exit 2.
- No held-out task is inconclusive.
- Verdict lists `sources: {c: {fixed, broke, net, n, margin}}` (counts), `rho`, `tokens`.

`clsrsi replicate --with O --without O` re-tests an admitted skill: `without` is the same harness minus the skill, on tasks that loaded it. Admit (keep the
skill) when removing it loses at least one task net; otherwise reject (drop it). No tasks at all is inconclusive.

`clsrsi trial wake|sleep --probes P --runner CMD --old H --new H --dir D [gate options] [--reps N]` does run, run, gate in one call, on that gate's splits only, and leaves
`incumbent.jsonl`, `candidate.jsonl` and `verdict.json` in D. In sleep mode without `--rho` it runs the incumbent a second time and measures rho.

## Rules for all gates
- Pairs match on (id, rep). Both sides must hold the same keys for the tasks used, every task in the gate's splits needs an outcome,
  and every outcome must be in the probe file; otherwise exit 2.
- If either side of a pair has `error`, the gate is inconclusive and lists the ids in `errors`.
- With reps > 1 each (id, rep) is one pair, `n` counts pairs, and `fixed`/`broke` list ids as `id#rep`.
- Booleans other than true/false/1/0, NaN, duplicate keys and rho outside [0, 1] are exit 2 with one plain line on stderr, never a traceback.
