# Research notes

How people build loops in which an agent edits its own prompts, skills, memory or code, how they decide which edits to keep, and what that
suggests for `clsrsi`. Nothing here is in the tool unless it says so. Sources were read on 26 December 2026.

## The short version

1. **Most loops do not let a broken task stop an edit.** Of 15 public code bases we read, 7 go by the overall score or keep everything, and 3 more
   list the broken tasks but do not act on them when they decide.
2. **The average hides real losses.** In one study all 16 evolved agents lost tasks they used to solve
   ([2611.07624](https://arxiv.org/abs/2611.07624)).
3. **Counting breaks is not enough if each task runs once.** In a second study, picking the better of two skills from one run each was right 49.7% of
   the time, the same as a coin toss ([2611.23068](https://arxiv.org/abs/2611.23068)). Our own wake gate has this weakness (next section).
4. **So the next work is on noise, not on cleverer edits:** repeat the comparison before accepting, and publish how often the gate accepts an edit that does nothing.

## How often the gate accepts an edit that does nothing

Our calculation, not a measurement, for a text edit. Take 36 independent wake tasks and 40 held-out tasks from one source, with the sleep gate in `edit` mode (the total may not fall). Two runs of the same harness disagree on a share `rho` of tasks, equally
often in each direction. Both sides are run fresh.

| `rho` | Useless edit passes wake once | Passes wake and sleep | Passes wake 4 times out of 4 | Edit that truly fixes 3 tasks passes wake once |
|---|---|---|---|---|
| 0.02 | 23% | 17% | 0.3% | 99.7% |
| 0.056 | 35% | 22% | 1.5% | 97% |
| 0.09 (the paper's value) | 39% | 23% | 2.2% | 93% |
| 0.20 | 43% | 24% | 3.3% | 84% |

At the paper's noise level, one wake comparison lets through about four useless edits in ten, and the sleep gate stops fewer than half of those. Asking for
four passes in a row cuts it to 2%, but an edit that truly fixes three tasks then gets through only 75% of the time. Picking the tasks by the old
version's stored results shifts these odds, in the edit's favour when the share of past failures among them is higher than
the harness's usual failure rate. `--rho` with `--pass-rate` estimates the net gain to expect from that alone.

<details><summary>The calculation</summary>

```python
from math import comb

def passes(n, rho, need, real=0):
    """Chance that fixed - broke, plus `real` certain fixes, is at least `need`."""
    return sum(comb(n, k) * rho**k * (1 - rho)**(n - k) * comb(k, up) / 2**k
               for k in range(n + 1) for up in range(k + 1) if 2 * up - k + real >= need)

wake = passes(36, 0.09, 1)                  # 0.385
sleep = passes(40, 0.09, 0)                 # 0.608, total rule only, one source
print(wake, wake * sleep, wake**4)          # 0.385 0.234 0.022
print(passes(33, 0.09, 1, real=3))          # 0.931
```

The per-source rule of the sleep gate is left out; it can only lower the second column.
</details>

## What each code base does before it keeps an edit

Checked against the source at the linked commit. "Acts on breaks" means a separate limit or veto on
tasks that passed before and fail now, beyond their effect on the total score.

| Project | Keeps an edit when | Acts on breaks | Allows for run-to-run noise | Licence |
|---|---|---|---|---|
| [GRASP](https://github.com/jomoll/GRASP/blob/9d7d125a3e9b46ed591692475eb07aff4ae67d34/grasp/cycle.py#L788) | fixes minus breaks (less a charge for newly broken tasks that end in an invalid action) beats the re-run old version, and it breaks no more than the old version does | yes | no | MIT |
| [SkillEvoReg](https://github.com/koenshen/SkillEvoReg/tree/c64ae9ad7476c7bcb9b1e93d00cb491cd9a001ef) | validation does not fall, gain exceeds a charge for added length, and no counterexample breaks | yes | optional repeats, off by default | none |
| [SRT](https://github.com/xinjian-Yi/SRT/blob/23a3e332b6c5ca83e26cc002850edf0d3ee936f1/SRT/srt/srt/controller.py#L131) | the skill's frozen test suite passes; otherwise up to 3 repairs. A new skill has no suite and goes in untested | yes, for changed skills | no | none |
| [Harness-Continual-Learning](https://github.com/RL-MIND/Harness-Continual-Learning/blob/692abf1/hcl/optimizer.py#L377) | enough new tasks solved, and old tasks forgotten within a budget (default zero) | yes | no | MIT |
| [hermes-agent-self-evolution](https://github.com/NousResearch/hermes-agent-self-evolution/blob/f2f35d5e4248820b092d25c17641792577e57f65/evolution/skills/evolve_skill.py#L356) | the held-out gain passes a paired significance test; protected tasks, if set up, can veto | optional | yes | MIT |
| [Agentic Harness Engineering](https://github.com/china-qijizhifeng/agentic-harness-engineering/blob/182ea06/evolve.py#L3114) | always; the agent itself decides on rollback next round | listed only | repeated runs | MIT |
| [ModularRSI](https://github.com/IQuestLab/ModularRSI/tree/ed1e545) | a review passes; a paired check on shared tasks runs after the edit is in and does not block | listed only | margin | mixed, part CC BY-NC |
| [harness-evolver](https://github.com/raphaelchristi/harness-evolver/blob/87fa761/skills/evolve/SKILL.md#L227) | it beats the best so far and meets its constraints, without a large rise in tokens or delay for a small gain | listed only, after the merge | no | MIT |
| [GEPA](https://github.com/gepa-ai/gepa/blob/a1c0d03/src/gepa/strategies/acceptance.py#L51) | the summed score on the same sample rises | no | no | MIT |
| [SkillOpt](https://github.com/microsoft/SkillOpt/blob/f0f55be/skillopt/evaluation/gate.py#L205) | the mean score rises; a periodic larger update skips the gate by default | no | no | MIT |
| [SkillOpt-Lite](https://github.com/EvolvingLMMs-Lab/SkillOpt-Lite/blob/4cb4eee/skillopt/evaluation/gate.py#L123) | the mean score rises; the periodic update skips the gate | no | no | MIT |
| [ACE](https://github.com/ace-agent/ace/blob/82709de/ace/ace.py#L781) | always, during a run; the final playbook is the one with the best validation accuracy | no | no | Apache-2.0 |
| [FlashRSI](https://github.com/RUC-NLPIR/FlashRSI/blob/c50a63f/flashrsi/core/algorithm.py#L161) (its ACE and AIDE2 only) | the best mean score on the development set | no | AIDE2 averages two runs | Apache-2.0 |
| [Meta-Harness](https://github.com/stanford-iris-lab/meta-harness/blob/58628b7/template/meta_harness.py#L82) | it runs; all valid versions stay in a ranked list | no | no | MIT |
| [ADAS](https://github.com/ShengranHu/ADAS/blob/2702bee/_mmlu/search.py#L236) | always; the final candidate goes into an archive once it has a result | no | reports an interval, does not use it | Apache-2.0 |

The authors' own [CLS-RSI repository](https://github.com/Azhou0/CLS-RSI) held only a placeholder, so there was no code to compare with. Projects with no licence can be read but not copied.

## Ideas worth taking

**From the gates closest to ours**
- **Re-run the old version next to the new one** instead of trusting stored results (GRASP). `clsrsi trial` already does; `clsrsi wake` on stored files does not.
- **A hard limit on breaks, beside the net count** (GRASP). Our wake gate admits a text edit that fixes ten and breaks nine. In GRASP's ablation, dropping the limit cost 7.0 points on
  MedAgentBench with gpt-oss-120b ([2605.29668](https://arxiv.org/abs/2605.29668)).
- **Try several candidates per round, then narrow the winner** if it broke something (GRASP). Dropping the gate altogether took 88.8% down to 63.5%.
- **Charge for length** (SkillEvoReg). An edit has to gain more than its added text costs, so instructions cannot grow for free.
- **Protected tasks**, any one of which vetoes the edit (hermes).
- **A test suite that travels with each skill**, plus a small number of repair attempts before rejection (SRT). Require a suite for new skills too, which SRT does not.

**From the studies of loops**
- **Check that the edit was actually used** before scoring it, and stop on a paired test over three runs. Without that test, neutral edits looked like progress in 62–76% of rounds after
  the loop had converged ([HarnessBank, 2607.13683](https://arxiv.org/abs/2607.13683)). `clsrsi` has the first half: a runner can report that a text
  edit was not loaded (`applied`).
- **Gate the merged result.** Two edits that each help can help less together. Of 4 evolved agents taken apart fully, 2 gained over 6 points less than the sum of their
  parts ([2611.07624](https://arxiv.org/abs/2611.07624)). [Self-Harness](https://arxiv.org/abs/2606.09498) merges accepted edits without a second check;
  [MetaRSI](https://arxiv.org/abs/2609.06396) re-scores the merged version.
- **Keep rejected edits.** A strict gate kept the best candidate in only 6 of 16 pools, against 15 for the original looser gates, most of which keep nearly everything (2611.07624).
  Being strict about what goes live is sensible; deleting the rest is not.
- **Test old kinds of task, not just old tasks.** Evolving on test-writing after bug-fixing took bug-fixing from 94–96% to 0–2%. A feature-writing second task did less
  damage: down to 68% in one method, 32% in the other. Most of the failures traced to new checks that suited only the new work ([2611.03219](https://arxiv.org/abs/2611.03219), one small model, 50 tasks).
- **Do not let the loop edit its own checks.** In a toy setting, an optimizer that only had to keep its checks *present* weakened them in 20 of 20 runs. Test cases derived from what each check
  is for caught it; 200 random ones did not ([2612.08369](https://arxiv.org/abs/2612.08369)).
- **Suspect large gains.** Where a benchmark's grader had a shortcut, repairing it cut the median gain from 17.6 to 0.8 points (2611.23068).

## How people run these loops in practice

Most loops share one shape: collect failures, have a model propose a small edit, score it, keep or drop it. They differ mainly in who decides.

| Who decides | Example | What was reported |
|---|---|---|
| A person merges a proposed change | [A review agent that edits its own prompt](https://akoskm.substack.com/p/my-agent-rewrites-its-own-prompt) | 27 proposals in 57 days, 16 merged, none reverted. No before/after test, so this does not show the edits helped |
| A person merges, tests must pass | [agent-auto-optimisation](https://github.com/mikeengland/agent-auto-optimisation) | a correction becomes new test cases, run 3 times each; they must fail on the old version |
| A with/without test | [harness-self-improvement](https://github.com/jasonphillip/harness-self-improvement) | since October no lesson has shown a benefit, so none has been added. Its weekly test had also been failing for ten weeks while reporting success |
| Test cases needed to merge, plus a weekly re-run of everything | [Google Cloud's agent skills](https://cloud.google.com/blog/topics/developers-practitioners/behind-the-scenes-how-we-build-test-and-scale-google-agent-skills) (vendor account) | catches drift from model or API changes; no rates given |
| The agent alone | [Hermes Agent issue 129221](https://github.com/NousResearch/hermes-agent/issues/129221) | a background review rewrote a skill, with no earlier copy to restore |

Noise is large outside the lab too. Identical runs on 168 tasks flipped about 32 results while the total barely moved ([2611.26361](https://arxiv.org/html/2611.26361v1)). Container resources alone moved a coding
benchmark by 6 points ([Anthropic](https://www.anthropic.com/engineering/infrastructure-noise)).

Memory needs the same care as instructions. GPT-5.4 failed 54% of a set of puzzles it had solved without memory once it was given its own condensed notes, and keeping the raw records worked better than forced
condensing ([2605.12978](https://arxiv.org/abs/2605.12978)).

We found no public account that gives how often automatically merged edits later had to be reverted.

## How we do it ourselves

We run a group of coding agents every day, with several loops that edit their instructions, notes and tools.

| Loop | What it edits | What decided before | Now |
|---|---|---|---|
| Message checker: rules that catch unclear or risky agent messages | rule code | its unit tests | `clsrsi` wake gate, run on every commit that changes the rules |
| Notes pass, several times a day | memory notes and start-up instructions | limits on size, a secret scan, and "nobody else changed the file" | unchanged; no before/after test yet |
| Review of past sessions | playbooks and instruction cards | the same limits, at most 6 files and 8 added lines each | unchanged |
| Rewriting notes as shared rules | rule texts many agents read | the editor's judgement | a test on held-out questions, judged by the `clsrsi` sleep gate; run by hand so far |
| Desk and clean-up reviews | nothing, they report | a person or an owning agent | no gate needed |

**What we tried first.** An earlier script of ours counted fixes and breaks for one loop. `clsrsi` replaces it with one file format for any loop.

**First trial, on past data.** We replayed 30 past edits to the message checker through `clsrsi`, using its labelled messages as tasks. The old rule had kept all of them. `clsrsi` admitted 27, could not judge the 2
oldest (no labels yet), and rejected 1: an edit that fixed nothing, broke 25 cases and had dropped 94 test messages. That edit had been reverted by hand 16 hours later. The checker gives the same answer every
time, so this says nothing about noise.

**Second trial, on prose.** We took 12 notes that record past corrections from the person in charge and had 84 multiple-choice situations written from them: similar cases, the same
lesson in another field, and look-alikes where the lesson should not apply. A cheap model (Claude Haiku 5.5) answered each one 4 times with each version of the text.

| Text the model was given | Right | Tokens per question |
|---|---|---|
| nothing | 75% | 282 |
| the 12 original notes | 97% | 1,502 |
| the same lessons as 12 general rules | 97% | 809 |
| all 12 squeezed into one card | 92% | 462 |

- General rules scored about the same as the full notes (difference +0.3 points, 95% interval −1.5 to +2.1) at about half the tokens. The single card was worse (−4.5 points, −7.4 to −1.5).
- Four of the 12 lessons were answered right every time with no text at all. On these questions the model already does them.
- The sleep gate rejected a deliberately damaged version (158 right down to 147, of 168). Of two automatic repairs of the card, tested on the held-out half, it kept one (155 to 158) and rejected the other
  (143 to 147), because that one lost ground on the similar cases.
- One run is not enough here either: a text compared with another run of itself was kept only 6 to 8 times in 12.
- Limits: 12 notes, one cheap model, multiple choice, and questions a model wrote from the same notes. It shows that a text can teach a lesson, not that agents behave better at work. The questions stay private.

**What we learned**
- An edit can pass by deleting the tests it breaks. That is why `--prior` exists; the paper does not cover it.
- Noise differs widely between jobs. Two runs of one agent setup disagreed on 5.6% of 216 tasks, and of another on 44% of 16. At the second level a single run can give either verdict.
- Limits on file count and size stop big accidents. They cannot tell a good edit from a bad one.
- Instructions in prose have no ready-made pass or fail. Past corrections can be turned into questions, but check the answer key: a second model answering blind disagreed with one question writer on 18 of 28,
  and each time the writer's own explanation supported the second model.
- Cheap models made good first readers but not final ones. In the table above, they had the wrong line or licence for 3 projects and left out something material for most others, so every row was checked again.

## What the CLS-RSI paper leaves open

- **It needs a clear pass or fail.** The authors say graded judges would raise the noise and widen the margin.
- **One target model.** They expect other models to need their own noise setting.
- **Many comparisons, no correction.** A loop that tries enough edits will pass some by luck. The paper keeps the narrow margin on purpose:
  a correction as it describes it would widen the margin and tolerate more losses.
- **Few held-out tasks** make the sleep gate cautious, so useful rules stay outside the core.
- **Slow drift.** This one is our reading: each accepted edit may lose a little within the margin. The paper measures the
  final version against the first (0.3–5.0% of question-answering tasks broken), but no gate enforces that.

## What to do next, in order

1. **Repeat before accepting.** Require several independent passes, or a stated confidence, and re-run the old version each time. It addresses the largest weakness we found.
2. **Report the useless-edit rate.** Run the unchanged harness against itself on your own tasks and show how often the gate says yes.
3. **Limit breaks as well as the net count**, with protected tasks that veto.
4. **Compare with a fixed starting version**, so small allowed losses cannot add up.
5. **Gate merged edits together**, and keep the rejected ones on file.
6. **Try it on real work in a prose loop.** The question test above is a first step; the open question is whether agents then need fewer corrections.
7. **Charge for length**, once the first six are settled.

Items 1 and 2 need no change to the tool today. For 1, run `clsrsi trial wake` several times and keep the edit only if every run exits 0; `--reps` is different, it pools all
attempts into one verdict. For 2, give it the same harness as `--old` and `--new` many times and report the share admitted.

## How these notes were made

Cheap models read the code bases and papers, and separate agents then checked each claim against the source. We read in full CLS-RSI and the method and results of GRASP. The two longest papers (MetaRSI and a
[survey of the field](https://arxiv.org/abs/2611.37168)) were read in part. Practice reports come from their public pages and are the authors' own claims. Not yet read, and probably
relevant to item 1: [2510.10232](https://arxiv.org/abs/2510.10232), [2607.00871](https://arxiv.org/abs/2607.00871), [2609.08175](https://arxiv.org/abs/2609.08175) and [2609.36043](https://arxiv.org/abs/2609.36043).
A good general introduction is Lilian Weng's [Harness Engineering for Self-Improvement](https://lilianweng.github.io/posts/2026-07-04-harness/).
