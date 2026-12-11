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
  K[("dev canaries<br/>docs/monitor-canaries.csv")] -->|once a day, first| KT["triage<br/>known answer"]
  KT -->|canary row| L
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

## The stamp

Each verdict row records what served it, so a model or rules change shows up in the numbers instead of hiding in them. Rows written before 2026-12-09 have no stamp and read as schema version 1. Newer rows have `schema_version: 2` and a `stamp`:

- `models`: the model ids that the provider responses reported, for each rung that ran. This is what served the verdict, not the configured name.
- `version` and `git_commit`: the rootcause package version, and the commit (`GITHUB_SHA` in Actions, else the source tree's `HEAD`).
- `rules_hash`: a hash of the rules and ladder source. `brief_hash`: a hash of the brief, when a model rung used one.

When a rung was served by more than one stamp in the report's 35 days, the report and the dashboard add a table with precision and abstain rate for each stamp. Read across that seam, not the pooled number. The seam uses the models and the two hashes only. Every merge changes the commit, so the commit would split the rows into many small groups. A ladder serves each rung with its own model. That alone is not a seam.

## The checks

Each check has one of three states: `ok`, `alert` or `insufficient`. `insufficient` means that the sample is too small to tell. The monitor never shows `insufficient` as `ok`.

| check | what it measures | needs labels | alerts when |
|---|---|---|---|
| `precision` | correct verdicts / labelled verdicts | yes | the drop is at least 10 points and the one-sided p-value is below 0.05 |
| `abstain_rate` | verdicts with no answer / all verdicts | no | the rate increases by 15 points or more |
| `flag_rate` | answers that a lint flags / answers | no | the rate increases by 15 points or more |
| `cost_per_verdict` | spend / verdicts | no | the cost doubles |
| `label_backlog` | verdicts older than 14 days with no label | no | more than half have no label |
| `canary` | known-answer cases against their expected result | no | a canary that met its expectation before misses it: once on the rules rung, three runs in a row on a model rung |

A change verdict is correct only when it names the guilty commit. A class match alone is not sufficient.

The precision check needs two conditions. The drop must be significant, and the drop must be large. With many labels, a small drop is significant. A small drop does not cause a page.

The report also gives the smallest drop that the current sample can find with 80% power. Read "no alert" together with this number. With 60 labels on each side and a precision of 85%, the monitor finds only drops of about 16 points or more.

## Can the check fail?

`tests/test_monitor.py` simulates the precision check:

- With no change in precision, the check alerts in less than 8% of 300 simulations.
- With a drop from 85% to 60%, the check alerts in more than 80% of 300 simulations.

The tests also make sure that a stalled labeller alerts, and that an increase in abstentions alerts with no labels.

## Canaries

Labels arrive days late, so the precision check sees a model or harness change late too. Canaries see it the next morning. Each day, before live triage, the monitor triages a fixed set of known-answer cases with each provider it runs and writes a canary row to the ledger. A canary row has its own kind. It never counts toward live precision, the other checks, the dashboard's live numbers or the pre-registered readout.

The set is in [`monitor-canaries.csv`](monitor-canaries.csv), with the reason for each pick. All 9 cases come from the dev split of `benchmarks/ci/`, never the held-out test split. They cover both classes, each of the four rules, and cases where no rule fires (a `change` and a `not_change`). A test checks the split, the class and the rule path of each pick.

A result is `right`, `abstained` or `wrong`, in that order. The rules provider is expected to abstain where no rule fires; every model is expected to be right. A rule set to abstain in `triage.STATES` (all four, since the stop rule in [rule-audit.md](rule-audit.md)) still fires and names itself in the run's note, so its canary on the rules provider is right when that rule fired, and wrong when another rule or none did. A canary fails a run when its result ranks below its expectation. The check:

- is `insufficient` before a canary has two runs, and when no canary ran in the last 36 hours;
- alerts on a canary that met its expectation on an earlier run and then fails. The rules are deterministic, so one miss on the rules rung alerts. A model rung alerts after three misses in a row. The dev sweep gives a prior of 3 misses in 51 for one Haiku run; at that rate three model canaries raise a false alarm in a month with chance 0.016, and a canary pushed down to 50% alerts within two weeks with chance 0.95 (`application/canary.py`, simulated in `tests/test_canary.py`);
- clears when the canary meets its expectation again.

When a rules change is meant to flip a canary, change its row in the list in the same pull request and give the reason. The test that runs the rules over the list fails until then.

On the rules provider canaries cost nothing. On the ladder they run only when the ladder runs, cost 3 model triages a day (Haiku, and Opus when the ladder escalates), and count toward `MONITOR_DAILY_CAP_USD` together with live triage. They run first, so a busy day cannot leave the check blind.

## The live ladder

The provider `ladder` runs the triage ladder on live failures. It uses the same rules, brief and escalation lint as the replay in `docs/ci-benchmark.md`.

```mermaid
flowchart LR
  B["new break"] --> R{"a rule fires?"}
  R -- yes --> V1(["verdict, rung rules, $0"])
  R -- no --> H["Haiku 5.5<br/>cite brief"]
  H --> L{"change answer<br/>with no commit,<br/>or no answer?"}
  L -- no --> V2(["verdict, rung cheap"])
  L -- "yes, and a commit<br/>is under test" --> O["Opus 5.5<br/>cite brief"]
  O --> V3(["verdict, rung strong,<br/>cost of both runs"])
```

- Each verdict row records the rung, the cost of each rung, the escalation reason, the number of commits under test and the newest commit. The last two let the report score the commit-count rule on the same break.
- A daily spend cap stops new ladder triage when the provider's spend for the current UTC day reaches the cap. The default is $1. The cap reads the ledger, so all passes in one day share it.
- The model rungs run through Claude Code (`claude -p`), as every benchmark model run did. They use the Claude Code sign-in, so a subscription pays for them and the dollar figures are API-price equivalents. If `ANTHROPIC_API_KEY` is set, Claude Code bills the key instead.
- When no commit is under test, the ladder does not escalate. No answer can name a commit there (deviation D1 in `docs/monitor-live-prereg.md`).

The live readings are pre-registered in [`docs/monitor-live-prereg.md`](monitor-live-prereg.md): the ladder against the commit-count rule, at the first 100 labelled verdicts.

## Backfill

`--since 30d` (or `--since YYYY-MM-DD`) lists the runs from that date, triages the breaks and labels the resolved ones in the same pass. Thus live numbers exist as soon as labels exist. Live triage never triages a benchmark case: it skips every run in `benchmarks/ci/labels.csv`. Only the canaries use benchmark cases, from the dev split, and they write canary rows, not verdicts. `--no-exclude-benchmark` turns this off.

```bash
uv run rootcause monitor run --repo OWNER/NAME --provider ladder --since 30d \
  --daily-cap-usd 1 --ledger monitor/ledger.jsonl
```

## The dashboard

`rootcause monitor dashboard` writes a static page with no script and no external request (`application/dashboard.py`). The top says how many failed runs the triage has read, in which repositories, and what each provider said. For each provider it then shows verdicts and spend by the week the run failed, and coverage and labelled precision against n, each with its 95% interval band. A table of the newest verdicts links each one to its GitHub run. Each number shows its n, and each rate shows a 95% interval. A small n gives a wide interval. Do not read a number with a small n as a result. Below 100 labelled verdicts, the size of the pre-registered readout, the page shows no precision headline: it shows progress toward 100, and the charts shade the region where n is below 100. Hover text comes from SVG titles, and every chart has a table under it.

The workflow writes the page to the `monitor-ledger` branch as `index.html`. To publish it, set Settings > Pages > Deploy from a branch > `monitor-ledger`, `/ (root)`.

## Monthly frozen sets

Once a month, `rootcause monitor freeze` turns the month's labelled breaks into a dated case set that never changes, split by repository into dev and test, so a later change can be judged on cases nobody has read. See [live-sets.md](live-sets.md).

## How to start it

1. Merge `.github/workflows/monitor.yml`. It runs each day at 06:17 UTC. You can also start it by hand.
2. Set the variable `MONITOR_REPOS` to the repositories to watch, separated by spaces. The default is this repository, plus the 110 in [`monitor-repos.txt`](monitor-repos.txt) once `MONITOR_TOKEN` exists, chosen by the rule in [live-scale.md](live-scale.md). The starter panel below was the default before that.
3. Add the secret `MONITOR_TOKEN`: the default token has a small hourly request budget. A fine-grained token with read access to public repositories is enough.
4. Optional: run `claude setup-token` and add the result as the secret `CLAUDE_CODE_OAUTH_TOKEN`. The workflow then runs the ladder next to the rules, billed to your Claude subscription. Turn extra usage off in your Claude account so that a run past your limits fails instead of being billed. Set the variable `MONITOR_DAILY_CAP_USD` to change the $1 cap, counted at API prices.
5. Create the label `monitor-alert` in this repository.
6. To backfill, start the workflow by hand with `backfill_since` set to `30d`.

To run one pass on your computer:

```bash
uv run rootcause monitor canary --ledger monitor/ledger.jsonl
uv run rootcause monitor run --repo OWNER/NAME --ledger monitor/ledger.jsonl
uv run rootcause monitor report --ledger monitor/ledger.jsonl --fail-on-alert
uv run rootcause monitor dashboard --ledger monitor/ledger.jsonl --out monitor/index.html
```

### Starter panel: 20 public Python repositories

The panel comes from the 55 benchmark repositories. These 20 have the newest Actions runs in the committed benchmark data (GitHub run ids increase with time), so their CI was active in November 2026. This session could not read other repositories through the GitHub API, so the activity was not checked again live. Benchmark cases are excluded automatically; the repositories are not.

| repository | newest benchmark run id | benchmark cases |
|---|---|---|
| numpy/numpy | 44969244228 | 1 |
| aio-libs/yarl | 44958570609 | 2 |
| matplotlib/matplotlib | 44933573494 | 4 |
| pytest-dev/pytest-asyncio | 44882498211 | 5 |
| dask/dask | 44864445442 | 5 |
| scikit-learn/scikit-learn | 44788374900 | 2 |
| pydantic/pydantic | 44767659644 | 4 |
| urllib3/urllib3 | 44754535247 | 5 |
| bokeh/bokeh | 44680865048 | 3 |
| pypa/pipx | 44661741143 | 2 |
| pandas-dev/pandas | 44578641860 | 4 |
| networkx/networkx | 44563841167 | 7 |
| scikit-image/scikit-image | 44555313166 | 1 |
| huggingface/huggingface_hub | 44548218666 | 1 |
| sympy/sympy | 44524099951 | 1 |
| scrapy/scrapy | 44441939033 | 5 |
| getsentry/sentry-python | 44397296615 | 2 |
| holoviz/panel | 44397232490 | 6 |
| pydata/xarray | 44377732566 | 6 |
| django/django | 44346380931 | 1 |

`MONITOR_REPOS` value:

```text
numpy/numpy aio-libs/yarl matplotlib/matplotlib pytest-dev/pytest-asyncio dask/dask scikit-learn/scikit-learn pydantic/pydantic urllib3/urllib3 bokeh/bokeh pypa/pipx pandas-dev/pandas networkx/networkx scikit-image/scikit-image huggingface/huggingface_hub sympy/sympy scrapy/scrapy getsentry/sentry-python holoviz/panel pydata/xarray django/django
```

### First live run

The first ladder backfill ran on 2026-12-05 on `OrenSegal/rootcause`, the one repository this session can read. `monitor-backfill/ledger.jsonl` has the rows. 7 breaks in 30 days. The ladder answered all 7: 3 from Haiku and 4 from Opus. It spent $0.90 at list price. The rules abstained on all 7. The labeller dropped all 4 breaks that had resolved (2: the fix merged another branch; 2: no tested commit touched the fix's files). Thus there is no labelled live number yet (n = 0). This run found deviation D1.

## Limits

- **The labels have the limits of the benchmark labels.** The same rules make them. See `benchmarks/ci/README.md`.
- **Many breaks get no label.** A pull-request re-run tests a new merge, so the rules drop it. Read the `dropped` column.
- **A label comes days after the verdict.** The precision check sees a regression only after the branches go green. The leading indicators move first.
- **The GitHub API lists at most 1,000 runs for one query.** A busy repository shows only its newest runs.
- **A model provider is triaged again, not replayed.** The monitor does not read the verdict that the triage action posted. For the rules provider, the result is the same. For a model, the result is a new sample from the same configuration.
