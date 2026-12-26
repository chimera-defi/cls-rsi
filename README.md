# clsrsi

[![tests](https://github.com/chimera-defi/cls-rsi/actions/workflows/test.yml/badge.svg?branch=main)](https://github.com/chimera-defi/cls-rsi/actions/workflows/test.yml)
[![Paper: arXiv 2612.35114](https://img.shields.io/badge/arXiv-2612.35114-b31b1b.svg)](https://arxiv.org/abs/2612.35114)
[![Licence: MIT](https://img.shields.io/badge/licence-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)

**A gate for agents that edit their own prompts, skills, rules or code.** Before an edit is kept, clsrsi compares the old and new harness task by
task and counts what the edit **broke**, not just what it fixed. One Python file, standard library only.

It is an independent implementation of the two gates in the paper [CLS-RSI](https://arxiv.org/abs/2612.35114) (arXiv 2612.35114). We are not its
authors, and this is not their code (their [repository](https://github.com/Azhou0/CLS-RSI) held only a placeholder README until they released
their own implementation on 26 December 2026).
Three things go beyond the paper and are ours: `--prior`, `--kind refactor` and a settable `--code-gain`.

## An edit it rejects

The harness in [`examples/deadline`](examples/deadline) is a list of patterns that should spot messages stating a deadline. It misses three. The
obvious fix, flagging any "by", "before" or "due", catches all three:

```sh
cd examples/deadline
python3 ../../clsrsi.py trial wake --probes probes.jsonl --runner "python3 runner.py" \
  --old old.txt --new broad.txt --dir out/broad-wake
```

The verdict, with the input hashes and some fields left out:

```json
{"gate": "wake", "decision": "reject", "reason": "net 0 vs gmin 1",
 "fixed": ["f1", "f2", "f3"], "broke": ["s3", "s4", "s5"], "net": 0, "n": 8}
```

The three it broke used to be right: "This song was written by Tom", "We met once before the conference" and "The delay was due to rain" are now
flagged as deadlines. A loop that only re-runs the failures would have kept this edit.

## Two gates

<img src="docs/gates.svg" width="400" alt="A proposed edit goes to the wake gate: kept if it fixes more than it breaks, otherwise rejected. To make a kept edit always-on it must also pass the sleep gate on held-out tasks.">

| Gate | Question | Tasks | Keeps the edit when |
|---|---|---|---|
| `wake` | May this edit go in? | recent failures and recently solved tasks | it fixes more than it breaks |
| `sleep` | May this rule go into the always-on core? | held-out tasks | no source of tasks loses more than re-run noise, and the total does not fall (or it costs no more tokens) |

## Quick start

Needs Python 3.10 or later, no install and no API key.

```sh
git clone https://github.com/chimera-defi/cls-rsi && cd cls-rsi
sh examples/deadline/run.sh
```

This puts two edits of that harness through both gates. Both fix the three known misses, but only one passes:

| Edit | Adds | Wake gate | Sleep gate |
|---|---|---|---|
| `broad.txt` | flag any "by", "before" or "due" | fixes 3, breaks 3: **reject** | fixes 2, breaks 5: **reject** |
| `narrow.txt` | "by tomorrow", "before noon", "due 5 …" | fixes 3, breaks 0: **admit** | fixes 2, breaks 0: **admit** |

## Use it on your own loop

1. Write a probe file, one task per line. `split` is `failure`, `solved` or `heldout`; `input` is whatever your runner needs.
   ```json
   {"id": "t1", "split": "failure", "input": "..."}
   ```
2. Write a runner: any command that reads `$CLSRSI_HARNESS` and `$CLSRSI_PROBES`, and writes one result per task to `$CLSRSI_OUT`.
   [`examples/deadline/runner.py`](examples/deadline/runner.py) is a complete one. A runner that calls an agent has the same shape.
   ```json
   {"id": "t1", "pass": true, "tokens": 1234}
   ```
3. Gate the edit:
   ```sh
   python3 clsrsi.py trial wake --probes probes.jsonl --runner "python3 runner.py" --old v1 --new v2 --dir out
   ```

Exit code 0 means keep the edit, 1 reject, 2 bad input, 3 not enough evidence. Keep an edit only on 0. The verdict is one JSON object naming every
task fixed and broken.

If the same harness can score differently on two runs, use `--reps`. The sleep gate measures that noise itself, or takes it as `--rho`.

[SPEC.md](SPEC.md) has the full contract, including code edits, refactors, re-testing a skill by removing it, and the three places it goes beyond the paper.

## Limits

- It needs tasks with a pass or fail answer. It does not write edits, choose tasks or schedule anything.
- Small probe sets give weak evidence. With 8 tasks, one lucky re-run can decide a verdict.
- Probes picked because the old harness failed them flatter any edit, even one that does nothing. `--rho` with `--pass-rate` reports the size of that effect.

## Research notes

[RESEARCH.md](RESEARCH.md) compares how 15 public projects decide which self-edits to keep, how we run our own loops, and what should come next. Its main
finding about this tool: if two runs of one harness disagree on 9% of tasks, a single wake comparison on 36 tasks accepts a useless text edit about four times in ten
(calculated), so repeat it.

## Tests

```sh
python3 -m unittest discover -s tests
```

MIT licence.
