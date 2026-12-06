# The CI benchmark as an Inspect task

`src/rootcause/interfaces/inspect_ci.py` exposes the CI benchmark to [Inspect](https://inspect.aisi.org.uk), so it can be run with any model Inspect supports and read in Inspect's log viewer. It needs the `inspect` extra:

```bash
uv sync --extra inspect
```

## What it is

| part | what it does |
|---|---|
| dataset | one sample per case in `benchmarks/ci/<split>` (`test`: 117 held-out cases; `dev`: 51). The input is the alert text. |
| scorer | `rootcause_grade`: builds a run record from the Inspect transcript and passes it to `application.evals.grade`, the grader behind every published number. It adds no pass rule of its own. |
| metrics | `change_accuracy`, `not_change_accuracy`, `balanced_accuracy` (their mean) and raw `accuracy` |
| `investigate()` | the model solver: six read-only telemetry tools and `submit_diagnosis`, under the cite brief of the held-out sweep |
| `head_commit()`, `commit_count()` | the two free rule baselines. They call no model. |

## The rule baselines

```bash
uv run inspect eval src/rootcause/interfaces/inspect_ci.py@ci_benchmark -T baseline=head-commit --model mockllm/model
```

```bash
uv run inspect eval src/rootcause/interfaces/inspect_ci.py@ci_benchmark -T baseline=commit-count --model mockllm/model
```

`--model mockllm/model` is Inspect's placeholder. A baseline never calls it. On the held-out split the task gives:

| baseline | change | not_change | balanced | raw |
|---|---|---|---|---|
| head commit | 94% (74 of 79) | 0% (0 of 38) | 47% | 63% |
| commit-count rule | 92% (73 of 79) | 39% (15 of 38) | 66% | 75% |

These are the figures of `scripts/ci_baselines.py`, `benchmarks/ci/README.md` and `docs/ci-benchmark.md`. That script computes them from `labels.csv` alone. Here each baseline submits a diagnosis per case and the grader scores it against the case's own truth, so the two routes are independent. `tests/test_inspect_ci.py` fails if they stop agreeing.

## A model

```bash
uv run inspect eval src/rootcause/interfaces/inspect_ci.py@ci_benchmark -T split=dev --model anthropic/claude-haiku-5-5
```

**No model has been run through this task.** The model path is tested only with a scripted mock model. Before quoting a model's number from it, note what differs from the published sweep:

- The loop is Inspect's generate loop, not the hand-written loop or Claude Code's.
- `rollback_deploy` is not offered, though the brief still mentions it.
- There is no budget, retry or crash-recovery layer. An Inspect error is Inspect's to report.
- Cost is not recorded in the grade (`cost_usd` is 0). Inspect's log holds token usage.

So a model's numbers from this task are not comparable with `docs/ci-benchmark.md` without saying so. Tune on `dev`. The `test` split is held out.

## Options

| option | values | default |
|---|---|---|
| `-T split=` | `dev`, `test` | `test` |
| `-T baseline=` | `head-commit`, `commit-count` | unset (run the model) |
| `-T root=` | path to the benchmark directory | `benchmarks/ci` in the checkout |
| `-T max_steps=` | most model turns per case | 15 |

The benchmark data is in the repository, not in the wheel. From an installed package, pass `-T root=` with a path to a checkout's `benchmarks/ci`.
