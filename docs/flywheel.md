# The flywheel: from production misses to a gated adapter

The monitor (`docs/monitor.md`) finds triage verdicts that are wrong in production. The flywheel makes these misses into new benchmark cases. The benchmark grows in frozen versions. A retrained adapter replaces the current adapter only when it passes a gate. The gate is fixed in advance in `finetune/PREREGISTRATION.md`.

This document tells you which steps are automatic and which steps a person must do.

## The loop

```mermaid
flowchart TD
  M["rootcause monitor run<br/>(automatic, daily)"] -->|verdict, label, raw run| L[("ledger.jsonl<br/>+ raw/")]
  L --> Q["rootcause monitor queue<br/>(automatic)"]
  Q -->|wrong, disagrees with rules,<br/>10% of correct| P{{"A person reviews<br/>each item"}}
  P -->|monitor promote<br/>--verdict right or wrong| C[("benchmarks/ci/candidates/<br/>scenario + verdicts.csv row")]
  P -->|--verdict uncertain| R[("review in ledger<br/>and CSV only")]
  C --> F{{"A person runs<br/>freeze_ci_benchmark.py version"}}
  F --> V[("benchmarks/ci/vN/<br/>manifest: ids, hashes, splits")]
  V --> T["retrain_and_gate.py<br/>train on vN train split"]
  T --> D["rootcause diff on vN held-out<br/>current against candidate"]
  T --> G["grader check<br/>can the grader fail?"]
  D --> X{"pre-registered gate"}
  G --> X
  X -- all rules hold --> S["CURRENT_ADAPTER.json<br/>names the candidate"]
  X -- a rule fails --> K["keep the current adapter"]
  S --> M
  K --> M
```

## Automatic steps and human steps

| step | who | what can go wrong without a person |
|---|---|---|
| Triage live failures and label them later | automatic | Nothing enters the benchmark here. |
| Build the review queue | automatic | The queue only selects. It does not decide. |
| Review a queue item | **a person** | An automatic label is a guess. Only a review makes it a truth. |
| Write the candidate case | automatic, after a review | `promote` refuses a review that it cannot turn into a valid case. |
| Freeze a new version | **a person** runs the command | A person decides when a version is complete. A person decides if a new repository goes to train. |
| Retrain, compare and decide | automatic | The gate rules are fixed. The script cannot change them. |
| Change the gate rules | **a person** | Record a deviation in `finetune/PREREGISTRATION.md` first. |

An unreviewed automatic label never enters the benchmark.

## 1. The review queue

Run this command:

```bash
uv run rootcause monitor queue --ledger monitor/ledger.jsonl
```

The queue holds three kinds of verdict:

- **Labelled wrong.** The automatic label and the verdict do not agree.
- **Disagrees with rules.** A model verdict and the rules provider do not agree. The class is different, or the blamed commit is different. The monitor records the rules answer next to each model verdict. The queue also reads verdicts from a `rules` provider in the same ledger.
- **Random correct sample.** About 10% of the verdicts that the label calls correct. A label rule can be wrong in the same way as the verdict. Only this sample can show that error.

The sample uses a hash of the repository and the run id. The same ledger always gives the same queue. A run that has a review does not go into the queue again.

Each item shows a link to the run, the verdict, the rules answer, the automatic label and the reason that the label rule gives. Use `--json` to get the queue as JSON. Use `--correct-rate` to change the 10% share.

## 2. Review and promote

Read the run on GitHub. Read the fix. Then record your review.

If the automatic label is right, run this command:

```bash
uv run rootcause monitor promote 12345678 --verdict right --note "The fix changed the file that the commit added."
```

If the automatic label is wrong, give the truth:

```bash
uv run rootcause monitor promote 12345678 --verdict wrong --truth-class not_change --category infrastructure --note "The runner had no disk space."
```

For a `change` truth, also give `--commit` with the guilty commit.

If you cannot tell, record that:

```bash
uv run rootcause monitor promote 12345678 --verdict uncertain --note "The log expired."
```

A review does these things:

1. It adds a `review` row to the ledger. The ledger stays append-only.
2. It adds a row to `benchmarks/ci/candidates/verdicts.csv`. The columns are the same as in `benchmarks/ci/verdicts.csv`. The round is `monitor`.
3. For `right` and `wrong`, it writes the case to `benchmarks/ci/candidates/<case_id>/`. The truth uses `grading: class`. A `change` truth cites the guilty commit. A `not_change` truth cites the first five error-level log lines. The raw run goes to `benchmarks/ci/candidates/provenance/<case_id>/`.

An `uncertain` review writes no case.

`promote` writes nothing when it cannot make a valid case. For example, it stops when the guilty commit is not a commit under test of the run. It also stops when there is no note.

`promote` needs the run as the triage read it. `rootcause monitor run --raw-dir DIR` keeps each triaged run. The default for `promote` is the `raw/` directory next to the ledger. `.github/workflows/monitor.yml` keeps `raw/` on the `monitor-ledger` branch. GitHub deletes run logs after 90 days by default. Without the kept run, a late review cannot become a case.

## 3. Freeze a version

Run this command to see the plan:

```bash
uv run python scripts/freeze_ci_benchmark.py version --dry-run
```

Then run it without `--dry-run`. The script writes `benchmarks/ci/v{N}/`:

- `manifest.json`: each case with its id, repository, class, split, path and content hash.
- `cases/`: the candidates that this version freezes. The script moves them from `candidates/`.
- `verdicts.csv` and `excluded.csv`: each review row that this version read, and the reason for each row that did not go in.

These rules apply:

- A case never moves to a different split. The script stops if a plan moves a case.
- A frozen case never changes. The script compares each hash before it writes. A changed file stops the script.
- A repository is in one split only.
- A new case from a known repository goes to the split of that repository.
- A new repository goes to the held-out split. To put a new repository in the train split, give `--train-repo OWNER/NAME`.
- Only rows with verdict `right`, or with label source `review`, go in. This is the same rule as the first freeze.
- The script never rewrites a version that exists.

Version 1 is the first freeze. It does not copy any case. Its manifest points to `benchmarks/ci/dev` as the train split (51 cases, 16 repositories) and to `benchmarks/ci/test` as the held-out split (117 cases, 39 repositories).

To read one split as a scenarios directory, run this command:

```bash
uv run python scripts/freeze_ci_benchmark.py materialize --split heldout --out work/heldout
```

The command makes one link per case. It stops if a hash does not agree with the manifest.

## 4. Retrain and gate

Run this command on a GPU computer:

```bash
uv run python scripts/retrain_and_gate.py --serve-cmd 'vllm serve Qwen/Qwen2.5-1.5B-Instruct --enable-lora --lora-modules current={current} candidate={candidate} --max-lora-rank 16'
```

The script does these steps:

1. It links the train split and the held-out split of the latest version.
2. It builds `train.jsonl` from the train split. It puts a fixed fifth of the train repositories in `val.jsonl`. The validation data selects the checkpoint only. The script never reads the held-out split for training. It stops if a repository is in both splits.
3. It trains the candidate adapter with `finetune/train_lora.py`.
4. It serves the current adapter as `current` and the candidate as `candidate`. It sweeps both on the held-out split.
5. It runs `rootcause diff` from `current` to `candidate`: on all cases, on `change` cases and on `not_change` cases.
6. It runs the grader check.
7. It applies the gate and writes `gate.json` and `gate.md`.

If there is no `finetune/CURRENT_ADAPTER.json`, `current` is the base model with no adapter. To gate a sweep that is complete, give `--results SWEEP_DIR`. The sweep must have configs named `current` and `candidate`. To decide without a change, give `--no-promote`.

### The gate

These rules come from "Decision rules" in `finetune/PREREGISTRATION.md`. `application/flywheel.decide` applies them. The candidate replaces the current adapter only if all rules are true:

1. The balanced accuracy of the candidate is higher. Balanced accuracy is the mean of the pass rate on each class.
2. The 95% interval of the paired gap on all held-out cases is above 0.
3. On each class, the 95% interval of the paired gap is not completely below 0. A class with no held-out case fails this rule.
4. The grader can fail. See the next section.

If a rule fails, the script keeps the current adapter. If all rules are true, the script writes `finetune/CURRENT_ADAPTER.json`. The file gives the adapter path, its hash, the version and the gate record.

### Can the grader fail?

A gate on a grader that passes wrong answers proves nothing. `application/grader_check.py` tests the grader with mutants, after the rules of litmus (github.com/OrenSegal/litmus). It uses `application/mutation.py` to give each mutant a verdict. No model is called.

For each case, the check makes the right answer from the truth. The right answer must pass all cases. Then it makes five wrong answers:

- Flip the class.
- Blame a different commit under test.
- Cite an id that is not in the case.
- Answer with no tool call.
- Give no answer.

Each wrong answer must fail at least one case that the right answer passed. A mutant that the check cannot try is "not run". "Not run" is not "killed". Thus the check fails when a split has no `change` case with more than one commit under test.

On 2026-12-05, the check ran on `benchmarks/ci/test` (117 cases) and on `benchmarks/ci/dev` (51 cases). The right answers passed all cases. The check killed all five mutants on each split. The "blame a different commit" mutant could run on 6 test cases and on 2 dev cases only. Most `change` cases have one commit under test. Thus the commit check of the grader rests on few cases.

## Limits

- The queue selects. It does not find all wrong labels. A wrong label that agrees with a wrong verdict and with the rules is found only by the 10% sample.
- A new repository goes to the held-out split by default. Thus the train split grows only from known train repositories, or from repositories that a person names with `--train-repo`.
- The gate compares two adapters on the latest held-out split. A held-out split that is small gives wide intervals. Then the gate keeps the current adapter, also when the candidate is better. That result is a power limit, not a tie.
- No adapter has gone through this gate yet. No training run and no gate run is recorded in this repository.
