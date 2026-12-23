# Pre-registration: does LoRA fine-tuning help a small model triage CI failures?

Status: registered on 2026-12-04, before any training run and before any model output on `benchmarks/ci/test`. Do not change this file after the first training run. Record any deviation in the "Deviations" section at the end, with the date and the reason.

## Question

A failed CI run on a pull request is given. Did a commit under test cause the failure? If yes, which commit?

The model gets one prompt per case and gives one JSON answer. It has no tools. `application/ci_prompt.py` builds the prompt. The training data and the evaluation use the same prompt text.

## Hypothesis

H1: LoRA fine-tuning of `Qwen/Qwen2.5-1.5B-Instruct` on CI failures from new repositories increases the balanced accuracy on `benchmarks/ci/test`, compared with the same base model and the same prompt.

H0: Fine-tuning does not change the balanced accuracy, or it decreases it.

## Data

- **Training data.** New cases that `scripts/mine_ci.py` mines from repositories with no case in `benchmarks/ci` (dev or test). `scripts/ft_build_dataset.py` stops with an error if a training case comes from a benchmark repository or is a benchmark run. The automatic rules in `adapters/github_actions.label` make the training labels. Nobody reviews these labels.
- **Validation data.** `benchmarks/ci/dev`, 51 cases from 16 repositories. The training script uses it only to select the checkpoint with the lowest validation loss.
- **Test data.** `benchmarks/ci/test`, 117 cases from 39 repositories: 79 `change` and 38 `not_change`. No step before the final sweep reads it.
- **Minimum size.** If fewer than 150 training cases remain after the leakage check and the dedupe, stop. Do not train. Report the count.

## Fixed settings

| setting | value |
|---|---|
| base model | `Qwen/Qwen2.5-1.5B-Instruct` |
| method | LoRA, rank 16, alpha 32, dropout 0.05, all linear layers |
| loss | on the answer tokens only (prompt-completion form) |
| optimizer | learning rate 2e-4, cosine schedule, 5% warm-up, 3 epochs |
| batch | 2 per device, 8 gradient-accumulation steps |
| maximum length | 4,096 tokens |
| class balance | off (no oversampling) |
| seed | 20261204 |
| checkpoint | lowest validation loss on `benchmarks/ci/dev` |
| decoding | greedy (temperature 0), at most 64 new tokens, 1 run per case |
| server | vLLM 0.34.0. `base` is the base model. `triage` is the base model with the adapter. |

The sweep file is `sweeps/ci-test-finetune.yaml`. The same commit holds this file and that sweep file.

## Grading

The grader is `application/evals.py` with `grading: class`, the same grader as all other CI benchmark results:

- A `change` answer passes when the truth is `change` and the answer names the guilty commit.
- A `not_change` answer passes when the truth is `not_change`.
- A reply that has no valid JSON, or that names a commit that is not in the case, is "no answer". No answer is a fail.
- A server error is a harness error. The sweep tries again. A harness error is never a wrong answer.

## Primary metric

**Balanced accuracy on `benchmarks/ci/test`**: the mean of the pass rate on `change` cases and the pass rate on `not_change` cases. The classes are not equal in size, so the raw pass rate can hide a model that always gives one class.

## Comparisons

Use `rootcause diff`. It pairs the two configurations case by case. It gives the paired gap, a 95% resampled interval, a sign test, and the minimum detectable effect.

1. **Primary.** `qwen-base` against `qwen-triage-lora`: on all 117 cases, on each class (`--class change`, `--class not_change`), and on the 96 single-commit cases (`--cases finetune/single-commit-test.txt`).
2. **Secondary.** `heuristic` (blame the head commit) against `qwen-triage-lora`, on all cases and on single-commit cases.

The single-commit reading is necessary. In this benchmark, `not_change` cases more frequently have more than one commit under test. A model can learn that shortcut. On single-commit cases (73 `change`, 23 `not_change`), the shortcut gives no information.

## Minimum detectable effect

The minimum detectable effect is for 80% power at a two-sided 5% level, with paired cases. It depends on the fraction of cases where the two configurations disagree. `application/stats.mde80` gives these values:

| cases where the two disagree | all 117 cases | 79 `change` cases | 38 `not_change` cases |
|---|---|---|---|
| 15% | 10.3 points | 12.5 points | 18.8 points |
| 20% | 11.6 points | 14.5 points | 21.7 points |
| 30% | 14.3 points | 17.7 points | 25.4 points |
| 40% | 16.6 points | 20.4 points | 29.7 points |

A true gain smaller than about 10 to 17 points on all cases can show as "no detectable difference". That result is a power limit, not a tie. Report it as a power limit.

## Decision rules

Write these results before you read the per-case output.

- **Fine-tuning helped** if all of these are true:
  1. The balanced accuracy of `qwen-triage-lora` is higher than that of `qwen-base`.
  2. The 95% interval of the paired gap on all 117 cases is above 0.
  3. On each class, the 95% interval of the paired gap is not completely below 0.
- **Fine-tuning did not help** if the interval of the paired gap on all cases includes 0, or the balanced accuracy of `qwen-triage-lora` is equal to or lower than that of `qwen-base`. If the interval includes 0, also report the minimum detectable effect from `rootcause diff`.
- **Fine-tuning made a trade** if rule 2 is true but the interval on one class is completely below 0. Report it as a trade, not as a gain.
- **Useful in practice** (secondary): the tuned model has a higher balanced accuracy than `heuristic` on the single-commit cases, and the paired interval is above 0. If it is not, the tuned model does not beat a rule that reads no log on the cases where the shortcut gives nothing.

## Also report

- The no-answer rate of each configuration. A base model that cannot write the JSON format fails for format, not for diagnosis. Report this separately, because it is the easiest gain for fine-tuning.
- The training-case count, the class counts, the number of repositories, and the owner-overlap warning from `scripts/ft_build_dataset.py`.
- Wall time per case. Cost is $0 because the model runs locally. Report GPU hours and the hourly price of the box.
- `finetune/out/triage-lora/run.json`: the data hashes and library versions.

## Known risks

- **The training labels have no review.** The same rules that proposed the benchmark labels make the training labels. The benchmark labels had a review; the training labels do not. The model can learn the rules, with their errors, and not the task.
- **The commit-count shortcut.** See "Comparisons".
- **Same owner, different repository.** The builder warns when a training repository has the same owner as a benchmark repository. Continuous-integration setups are often the same across one owner.
- **One run per case.** Greedy decoding on vLLM is almost deterministic, but not fully. The interval resamples cases, not runs.

## Deviations

Recorded on 2026-12-05, before any training run that produces an adapter for evaluation, and before any model output on any benchmark case. The only runs before this record were two optimizer steps on fold 0, to measure the speed. That run saved nothing.

The study as run is the design below. The sections above stay as the original plan.

### D1. Leave-repository-out cross-validation replaces mined training data

**Reason.** Mining needs the GitHub Actions API for public repositories. The session that runs the study cannot reach it, and no computer of the author was available. Thus no new training cases exist.

**Design as run.** `finetune/cv.py` puts each of the 55 repositories into one of five folds. A fold has 33 or 34 cases. For fold k, the adapter trains on the four other folds (134 or 135 cases) and gives answers on fold k. Thus each of the 168 cases gets one answer from an adapter that never saw its repository. The labels are the reviewed benchmark labels, not unreviewed mined labels.

**Consequences.**

- The 150-case stop rule is not met (134 to 135 per fold). The study continues because the labels are reviewed. Report the count.
- These Qwen results use the test-split cases as training data in other folds. They are not "held-out set" results in the sense of `sweeps/ci-test.yaml`. The Claude results in that sweep do not change.
- Repositories do not overlap between training and grading. Owners can overlap (for example two repositories of one organization). Report the owners that are in more than one fold.
- Fold 1 has only 4 `not_change` cases. Do not read per-fold class results. Read the pooled 168 answers.

### D2. The model and the server

- Base model: `Qwen/Qwen2.5-0.5B-Instruct`, not 1.5B. Reason: CPU only. One training example takes about 25 seconds for 0.5B.
- Float32 on 4 CPU threads.
- Serving: `finetune/serve_cpu.py` (transformers, greedy, at most 64 new tokens), not vLLM. The rootcause `openai-compat` provider calls it, so the real grader grades each answer.

### D3. Training length and checkpoint

- 2 epochs, not 3. Reason: 3 epochs on 5 folds takes about 14 hours on this CPU.
- No checkpoint selection. No validation split remains, because each case is in the grading fold of one adapter. The adapter after the last step is the adapter that gives the answers.
- Batch 1 with 8 accumulation steps (effective batch 8, not 16).
- All other settings stay: LoRA rank 16, alpha 32, dropout 0.05, all linear layers, learning rate 2e-4, cosine schedule, 5% warm-up, loss on the answer tokens only, seed 20261204.

### D4. Primary metric and comparisons as run

**Primary.** Balanced accuracy over the 168 answers, `qwen-base` against `qwen-cv`, paired by case with `rootcause diff`.

**Secondary readings**, each with `rootcause diff`:

1. Each class (`--class change`, `--class not_change`).
2. The 136 single-commit cases (100 `change`, 36 `not_change`).
3. The 117 test-split cases.
4. `qwen-cv` against `heuristic` (blame the head commit).
5. `qwen-cv` against the commit-count rule: "not caused" when more than one commit is under test, otherwise blame the head commit. This rule reads no log. On all cases it uses the known leak. A tuned model that only learns the leak does not beat it on single-commit cases.

The decision rules in "Decision rules" apply unchanged, to the 168 answers in place of the 117 test cases.

**Minimum detectable effect**, 80% power, two-sided 5%, paired (`application/stats.mde80`):

| cases | 15% disagree | 20% | 30% | 40% |
|---|---|---|---|---|
| all 168 | 8.4 | 9.8 | 11.9 | 13.8 |
| 108 `change` | 10.5 | 12.3 | 14.9 | 17.2 |
| 60 `not_change` | 14.4 | 16.6 | 20.3 | 23.5 |
| 136 single-commit | 9.3 | 10.8 | 13.3 | 15.3 |

### D5. Also report

- The no-answer rate of each configuration (invalid JSON, or a commit that is not in the case).
- The training loss per fold and the training time per fold (`finetune/cv/fold*/lora/run.json`).
- The class of each answer, not only pass or fail. A model that always says `change` passes about 64% of cases and has a balanced accuracy near 50%.

### D6. Holm correction on the secondary readings (2026-12-05, before any adapter was graded)

D4 names one primary reading and eight secondary readings. The primary reading stays as registered, with no correction. The eight secondary readings are now corrected together with the Holm method at alpha 0.05, on exact sign-test p-values (`finetune/analyze_cv.py`). This makes the secondary readings stricter. It does not change the primary reading or any decision rule. Reason: the held-out Claude sweep read 21 comparisons with no correction, and one headline result did not survive Holm. No fold had been graded when this change was committed: training of fold 1 was in progress.

### D7. Newer vLLM and transformers pins (2026-12-22, after the CPU study)

`finetune/requirements.in` moves from vLLM 0.34.0 to 0.35.0 and from transformers 5.22.2 to 5.25.1. Reason: advisory GHSA-p9cj-vqc4-6qf6 (CVE-2026-145808, model-pin bypass in `transformers serve`) is fixed in transformers 5.25.0, and vLLM 0.34.0 requires a version below 5.23.0. The transitive pins in `finetune/requirements.txt` change with them.

The "server" row under "Fixed settings" still reads vLLM 0.34.0, as registered. A GPU run would now serve on 0.35.0.

The reported results do not change. They come from the CPU run (D2), which did not use vLLM. It ran on the old version: `finetune/cv/fold*/lora/run.json` records transformers 5.22.2. The CPU reproduction steps in `finetune/RESULTS.md` install from the same lockfile, so a new run gets transformers 5.25.1. The new pins were not exercised: the GPU path (`finetune/run_gpu.sh`, `finetune/train_lora.py`) has never been run, and the CPU study was not run again.
