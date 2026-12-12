# Monthly frozen live sets

The 117 held-out benchmark cases are spent for design: the rule audit read them rule by rule ([rule-audit.md](rule-audit.md)). A later change to the rules or the brief therefore needs cases nobody has read. The live monitor makes them: each labelled break in its ledger is a real failure with a label from the build's own history ([monitor.md](monitor.md)). Once a month those labels are frozen into a dated set.

## What a set is

`rootcause monitor freeze --month YYYY-MM` reads the ledger and writes `benchmarks/live/YYYY-MM/`:

- `dev/<case>/` and `test/<case>/`: one scenario directory per case, in the benchmark's format (`scenario.yaml` with a class-graded truth, `logs.jsonl.gz`, `traces.json`, `deploys.json`, `metrics.json`). A change case cites the guilty commit; a not-change case cites the first five error lines, as the miner does.
- `provenance/<case>/`: `run.json.gz` and `commits.json` as read back from GitHub, and `case.json`, the ledger's label and each provider's verdict stamp. No telemetry tool reads this directory.
- `labels.csv`: the benchmark's columns, plus `label_rule` (`rerun`, `environment` or `fix`, below).
- `manifest.json`: the month, the cut-off time, the split seed, the ledger's sha256, every case with its label source and stamps, the labelled breaks that could not be read back and why, and the sha256 of every other file.

A case goes in when its break failed in that month, it carries a class label at the cut-off, and it is not a benchmark case or a case of an earlier set. Canary rows have their own kind in the ledger and are never live verdicts, and canaries are benchmark cases anyway. A label written after the cut-off does not count, and that break never enters a later set: a set is the month's breaks as labelled by the cut-off. Each run is read again through read-only `gh` calls, the way the monitor read it. A run GitHub no longer serves (logs expire) is listed under `unreadable` with its reason, never dropped silently.

Each repository goes to dev or test by a hash of its name with the seed in `application/freeze.py` (half to each), not by a shuffle of one month's repositories. A repository stays on the same side in every set, so a change designed on dev parts never sees a test repository. Of the eight repositories the monitor watched by default before deviation D7, `OrenSegal/rootcause`, `pytest-dev/pytest-asyncio`, `urllib3/urllib3`, `scrapy/scrapy` and `holoviz/panel` are on the test side; `aio-libs/yarl`, `networkx/networkx` and `pydantic/pydantic` on dev. The panel is now 111 repositories ([live-scale.md](live-scale.md)); the hash reads one name at a time, so adding a repository moves no other, and `tests/test_freeze.py` pins these eight sides.

## Label sources

A live label has one of three sources, read from its reason (`application/freeze.label_source`):

- `rerun`: a re-run of the same commit passed.
- `environment`: the miner's environment-error pattern matched. The miner's pattern is a copy of the `environment` rule's pattern, so these labels are not independent evidence for that rule.
- `fix`: the files the fix changed.

`labels.csv` writes `rerun` labels as label source `rerun` and the other two as `rule`, as the benchmark does. No live label is reviewed by a person.

## Never changed

Once committed, a set is immutable. `frozen.sha256` lists the sha256 of each set's manifest, and the manifest lists the sha256 of every other file. `tests/test_freeze.py` fails when a file is added, removed or edited, and `freeze` refuses a month that exists. A mistake in a set is fixed by a deviation note and a new set, not an edit.

## The workflow

`.github/workflows/freeze.yml` runs on the 8th of each month, a week after the month ends so its breaks have time to be labelled. It freezes last month and opens a pull request with the set on a `freeze/YYYY-MM` branch. It never pushes to main. A month with no labelled break writes nothing and opens nothing, so an empty set never becomes immutable.

## How many cases, and what they can detect

From the ledger on 2026-12-09 (`uv run python scripts/live_power.py LEDGER`):

| month | breaks triaged | class labels | on the test side |
|---|---|---|---|
| 2026-11 | 7 | 0 | 0 |
| 2026-12 | 1 | 0 | 0 |

The monitor watches only this repository until the `MONITOR_TOKEN` secret exists, and none of its 8 breaks has a class label: the labeller dropped every one it has resolved (a fix that merged another branch, or no single tested commit touching the fix's files). So today a monthly set has **zero cases**, and a test part will stay near zero for months.

What a test part of a given size could detect, for a flip of `triage.STATES`, from the same script. The spread is the per-case difference between the ladder with every rule answering and with every rule held, on the 117 held-out cases (sd 0.348; 21 cases differ). That is the largest change a flip can make, so a single rule's flip moves fewer cases. Minimum detectable effect at 80% power (`stats.mde80`, as `rootcause diff` computes it):

| cases in a test part | detectable gap (points) |
|---|---|
| 5 | 57.9 |
| 10 | 34.6 |
| 20 | 23.0 |
| 40 | 15.8 |
| 117 | 9.1 |

A 10-point gap needs about 96 cases and a 5-point gap about 381 (`stats.n_for_mde`). At today's rate that is years of one repository. With the token and the 111-repository panel of deviation D7, a rules-only dry pass projects about 20 to 70 test-side cases a month that the gate can use, because the gate needs a ladder verdict and the ladder runs under a $1 daily cap; that detects gaps of about 12 to 23 points ([live-scale.md](live-scale.md)). It is a projection, not a measured month. **Today, too few.** The gate that reads these sets ([loop.md](loop.md)) reports `insufficient`, not a pass, until a test part is large enough to judge a change.
