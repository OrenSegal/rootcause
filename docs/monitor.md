# Online evals: the triage monitor

The offline benchmark grades the triage on frozen cases. The monitor grades the triage on live failed runs. This document tells you how the monitor gets labels, which checks it does, and how to start it.

## The problem

A verdict has no truth when the triage writes it. The repository gives the truth later:

- When a re-run of the same commit passes, the failure was flaky. The change did not cause it.
- When the branch goes green, the fix shows which files changed. If those files match exactly one commit under test, that commit caused the failure.

The function `label` in `adapters/github_actions.py` makes these labels. The benchmark uses the same function. Thus a live label and a benchmark label have the same meaning.

## The flow

```mermaid
flowchart LR
  GH[("GitHub Actions runs")] -->|list, read-only| B["breaks()<br/>first red run after green"]
  B --> S{"sampled?<br/>hash of run id"}
  S -- no --> X["skip"]
  S -- yes --> T["triage now<br/>rules or a model"]
  T -->|verdict row| L[("ledger.jsonl<br/>append-only")]
  B -->|branch went green| F["label()<br/>fix files vs commits"]
  F -->|label row| L
  L --> R["report<br/>last 7 days vs 28 days before"]
  R --> C{"any check<br/>alerts?"}
  C -- yes --> I["open or update<br/>the alert issue"]
  C -- no --> D["summary only"]
```

## The two passes

1. **Triage.** The monitor lists completed runs. It finds each break: the first red run after a green run on the same workflow and branch. It keeps a sample of breaks. It triages each new break and writes a verdict row.
2. **Label.** On a later pass, a break can have a green run after it. The monitor reads the fix and writes a label row. When the labelling rules cannot decide, the label row has no class and gives the reason. The report counts these rows as "dropped". It does not hide them.

The sample uses a hash of the repository name and the run id. Each pass selects the same runs. Two machines select the same runs.

The ledger is append-only. A new row for the same run replaces the old row when the monitor reads the ledger. Thus the file is also the audit trail.

## The checks

Each check has one of three states: `ok`, `alert` or `insufficient`. `insufficient` means that the sample is too small to tell. The monitor never shows `insufficient` as `ok`.

| check | what it measures | needs labels | alerts when |
|---|---|---|---|
| `precision` | correct verdicts / labelled verdicts | yes | the drop is at least 10 points and the one-sided p-value is below 0.05 |
| `abstain_rate` | verdicts with no answer / all verdicts | no | the rate increases by 15 points or more |
| `flag_rate` | answers that a lint flags / answers | no | the rate increases by 15 points or more |
| `cost_per_verdict` | spend / verdicts | no | the cost doubles |
| `label_backlog` | verdicts older than 14 days with no label | no | more than half have no label |

A change verdict is correct only when it names the guilty commit. A class match alone is not sufficient.

The precision check needs two conditions. The drop must be significant, and the drop must be large. With many labels, a small drop is significant. A small drop does not cause a page.

The report also gives the smallest drop that the current sample can find with 80% power. Read "no alert" together with this number. With 60 labels on each side and a precision of 85%, the monitor finds only drops of about 16 points or more.

## Can the check fail?

`tests/test_monitor.py` simulates the precision check:

- With no change in precision, the check alerts in less than 8% of 300 simulations.
- With a drop from 85% to 60%, the check alerts in more than 80% of 300 simulations.

The tests also make sure that a stalled labeller alerts, and that an increase in abstentions alerts with no labels.

## How to start it

1. Merge `.github/workflows/monitor.yml`. It runs each day at 06:17 UTC. You can also start it by hand.
2. Optional: set the variable `MONITOR_REPOS` to the repositories to watch, separated by spaces. The default is this repository.
3. Optional: to watch another repository, add the secret `MONITOR_TOKEN`. The token must have read access to the actions of that repository.
4. Create the label `monitor-alert` in this repository.

To run one pass on your computer:

```bash
uv run rootcause monitor run --repo OWNER/NAME --ledger monitor/ledger.jsonl
uv run rootcause monitor report --ledger monitor/ledger.jsonl --fail-on-alert
```

To grade a model on live traffic, use `--provider anthropic --sample 0.2`. The model then triages one break in five. The ledger keeps the verdicts of each provider apart. Use `report --provider NAME` to read them.

## Limits

- **The labels have the limits of the benchmark labels.** The same rules make them. See `benchmarks/ci/README.md`.
- **Many breaks get no label.** A pull-request re-run tests a new merge, so the rules drop it. Read the `dropped` column.
- **A label comes days after the verdict.** The precision check sees a regression only after the branches go green. The leading indicators move first.
- **The GitHub API lists at most 1,000 runs for one query.** A busy repository shows only its newest runs.
- **A model provider is triaged again, not replayed.** The monitor does not read the verdict that the triage action posted. For the rules provider, the result is the same. For a model, the result is a new sample from the same configuration.

## What comes next

The monitor finds misses. `docs/flywheel.md` tells you how a person reviews them and how a reviewed miss becomes a benchmark case.
