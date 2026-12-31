# Results: LoRA fine-tuning of a small model for CI triage

Status: final. Graded on 2026-12-05. The design is in `PREREGISTRATION.md`, with deviations D1 to D6. All deviations were committed before the first adapter was graded.

## Summary

- **Primary reading: fine-tuning helped.** The balanced accuracy of `Qwen2.5-0.5B-Instruct` went from 39.1% to 54.9% over the 168 cases. The paired gap is +15.8 points (95% interval +7.2 to +24.3). All three registered conditions are true.
- **The gain is on `change` cases.** The pass rate on `change` cases went from 39.8% to 81.5%. On `not_change` cases it went from 38.3% to 28.3%. That drop is not significant (interval −23.3 to +3.3), but the tuned model says `change` much more frequently.
- **"Useful in practice": not met.** On the 136 single-commit cases, the tuned model does not beat a rule that blames the head commit. The gap in balanced accuracy is +8.3 points, but the interval is −0.1 to +16.6. It includes 0.
- **The commit-count rule is better on all cases.** That rule reads no log. It has a balanced accuracy of 66.3%, against 54.9% for the tuned model (gap −11.4, interval −20.8 to −1.9; Holm p = 0.033 on the pass-rate sign test).

Conclusion: a 0.5B model learns the answer format and the prior "the head commit caused it". It also learns a small log signal: it finds 11 of 36 `not_change` cases among the single-commit cases, where the head-commit rule finds 0. This study cannot show that this signal is larger than its cost on `change` cases.

## Design as run

```mermaid
flowchart LR
    B[168 reviewed cases<br/>55 repositories] --> F[5 folds by repository<br/>33 or 34 cases each]
    F --> T[For fold k: train LoRA<br/>on the other 4 folds<br/>134 or 135 cases, 2 epochs, CPU]
    T --> S[serve_cpu.py<br/>base and fold k adapter<br/>greedy, 64 tokens]
    S --> G[rootcause sweep<br/>class grader]
    G --> P[Pool 168 answers<br/>each from an adapter<br/>that never saw its repository]
    P --> R[analyze_cv.py<br/>rootcause diff, balanced accuracy,<br/>Holm on secondary readings]
```

- Base model: `Qwen/Qwen2.5-0.5B-Instruct`, float32, CPU (D2).
- LoRA rank 16, alpha 32, dropout 0.05, all linear layers. Learning rate 2e-4, cosine schedule, 5% warm-up. Effective batch 8. Loss on answer tokens only. Seed 20261204. 2 epochs (D3). No checkpoint selection.
- One answer per case, greedy decoding, at most 64 new tokens.
- The grader is `application/evals.py` with `grading: class`. It is the grader of all other CI benchmark results.

## Primary metric: balanced accuracy

Balanced accuracy is the mean of the pass rate on `change` cases and the pass rate on `not_change` cases. The 95% interval comes from 10,000 paired draws that resample cases within each class.

| A | B | cases | A | B | gap, B minus A |
|---|---|---|---|---|---|
| qwen-base | qwen-cv | all (168) | 39.1% | 54.9% | +15.8 (+7.2 to +24.3) |
| qwen-base | qwen-cv | single-commit (136) | 37.7% | 58.3% | +20.6 (+9.8 to +31.2) |
| heuristic | qwen-cv | all (168) | 47.2% | 54.9% | +7.7 (+1.0 to +14.6) |
| heuristic | qwen-cv | single-commit (136) | 50.0% | 58.3% | +8.3 (−0.1 to +16.6) |
| commit-count | qwen-cv | all (168) | 66.3% | 54.9% | −11.4 (−20.8 to −1.9) |
| commit-count | qwen-cv | single-commit (136) | 50.0% | 58.3% | +8.3 (−0.1 to +16.6) |

On single-commit cases, the heuristic and the commit-count rule give the same answers. Thus their two rows are equal.

## Pass rate by class

| config | `change`, all (108) | `not_change`, all (60) | `change`, single-commit (100) | `not_change`, single-commit (36) |
|---|---|---|---|---|
| heuristic (blame the head commit) | 94.4% | 0.0% | 100.0% | 0.0% |
| commit-count rule | 92.6% | 40.0% | 100.0% | 0.0% |
| qwen-base | 39.8% | 38.3% | 42.0% | 33.3% |
| qwen-cv | 81.5% | 28.3% | 86.0% | 30.6% |

## Decision rules

The rules are from `PREREGISTRATION.md`, applied to the 168 answers (D4).

| rule | condition | result |
|---|---|---|
| Helped, 1 | balanced accuracy of `qwen-cv` is higher than `qwen-base` | true: 54.9% against 39.1% |
| Helped, 2 | 95% interval of the paired gap on all cases is above 0 | true: pass rate +14.3 to +32.1; balanced accuracy +7.2 to +24.3 |
| Helped, 3 | on each class, the interval is not completely below 0 | true: `change` +31.5 to +51.9; `not_change` −23.3 to +3.3 |
| Trade | rule 2 true and one class interval completely below 0 | false |
| Useful in practice | higher balanced accuracy than `heuristic` on single-commit cases, interval above 0 | false: interval −0.1 to +16.6 |

**Verdict: fine-tuning helped. It is not useful in practice.**

## Secondary readings, Holm-corrected (D6)

Exact two-sided sign tests on the cases where the two sides disagree. The eight readings are corrected together.

| reading | B better | A better | p | Holm p |
|---|---|---|---|---|
| qwen-base vs qwen-cv, `change` | 47 | 2 | 4.4e-12 | 3.5e-11 |
| qwen-base vs qwen-cv, `not_change` | 6 | 12 | 0.24 | 0.95 |
| qwen-base vs qwen-cv, single-commit | 51 | 8 | 9.1e-09 | 6.3e-08 |
| qwen-base vs qwen-cv, test split (117) | 33 | 13 | 0.0045 | 0.027 |
| heuristic vs qwen-cv, all | 19 | 16 | 0.74 | 1 |
| heuristic vs qwen-cv, single-commit | 11 | 14 | 0.69 | 1 |
| commit-count vs qwen-cv, all | 13 | 32 | 0.0066 | 0.033 |
| commit-count vs qwen-cv, single-commit | 11 | 14 | 0.69 | 1 |

The pass-rate sign test against the heuristic on single-commit cases shows no difference (p = 0.69). The balanced-accuracy interval almost excludes 0. The two tests weigh the classes differently: the sign test counts each case once, and balanced accuracy gives the 36 `not_change` cases the same weight as the 100 `change` cases. Neither test passes the registered rule.

## Also report (D5)

**Answers.**

| config | answered | no answer | said `change` | said `not_change` |
|---|---|---|---|---|
| qwen-base | 149 | 19 | 75 | 74 |
| qwen-cv | 165 | 3 | 133 | 32 |

Format fixes explain at most 16 of the 39 net cases that the tuned model gained. Most of the gain comes from more `change` answers that name the correct commit.

**Training.** Each fold trained for 2 epochs on 4 CPU threads.

| fold | training rows | seconds | final train loss | adapter sha256 (first 16) |
|---|---|---|---|---|
| 0 | 134 | 7,424 | 0.044 | a3eacfb2d47c48d7 |
| 1 | 134 | 4,576 | 0.049 | 78f419a038628b53 |
| 2 | 134 | 4,815 | 0.057 | a9da4a09cfe2a5a5 |
| 3 | 135 | 4,543 | 0.052 | 87fc7d062fa1a03c |
| 4 | 135 | 3,873 | 0.042 | c561971684702194 |

Total training time: 7.0 hours on CPU. The adapters (45 MB each) are not in the repository. `finetune/cv/fold*/lora/run.json` has the data hash, the loss log and the library versions (torch 2.14.0, transformers 5.22.2, trl 1.19.0, peft 0.22.0).

**Time per case.** Median 3.0 s for `qwen-base` and 3.4 s for `qwen-cv`, on CPU. Cost is $0: the model runs in the session container.

**Owners in more than one fold.** `aio-libs` (folds 0, 1, 3), `encode` (0, 2, 3), `ipython` (0, 4), `pypa` (0, 1, 3, 4), `pytest-dev` (1, 2, 3), `python-poetry` (3, 4). No repository is in two folds. CI setups across one owner can be similar, so the adapters may have seen near copies of some setups.

## Limits

- **Small model, small data.** 0.5B parameters and 128 to 133 training cases per fold. A larger model or more data can give a different result. This study does not test that.
- **Not a held-out result.** Each test-split case was training data for four of the five adapters (D1). Do not compare these numbers with the Claude results in `results/sweeps/ci-test-2026-11-23/`.
- **One run per case.** Greedy decoding on CPU is deterministic for one build. The intervals resample cases, not runs.
- **Balanced accuracy has no `rootcause diff` support.** `analyze_cv.py` computes it with a class-stratified bootstrap. The decision rules use the pass-rate interval from `rootcause diff` and the balanced-accuracy interval. Both agree on every rule.
- **Fewer rows were trained on than recorded (found 2026-12-31).** TRL cuts a row at 4,096 tokens and the answer comes last, so rows over the limit lost their answer and were dropped without a word. The folds trained on 128, 130, 128, 133 and 129 cases, not the 134 or 135 that this page and `run.json` give. The logged epochs show it (`tests/test_preflight.py`). Six cases (4 `change`, 2 `not_change`) were over the limit, so no adapter trained on them. The scores above are what those adapters scored, and no case was dropped from grading. What the six would have changed is not known. The trainers now stop on such rows (`finetune/preflight.py`).
- **Training loss is low.** A final loss of 0.04 to 0.06 on 128 to 133 cases means the adapters fit the training answers almost fully. They may have learned the class prior more than the log.

## How to reproduce

```bash
uv venv .venv-cpu && uv pip install -p .venv-cpu -r finetune/requirements.txt
bash finetune/train_all_cpu.sh     # about 7 hours on 4 CPU threads
bash finetune/eval_cv_cpu.sh       # about 25 minutes; writes finetune/cv/results/
```
