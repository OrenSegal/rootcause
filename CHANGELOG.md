# Changelog

## Unreleased

- `ci-triage --provider openai-compat` and the triage Action (`api-key`, `base-url`, `model`) give a model's verdict with your own key on any OpenAI-compatible API: the model's sentence and the log lines it cites, kept only when the prompt showed them. A missing URL or model is named before any request, a failed call shows its error in the verdict, and a no-key run that abstains says how to add a key. Not measured on hosted models (`docs/actions.md`).
- `scripts/resample_gaps.py` prints the paired gaps `docs/results.md` draws across sweeps, and what a sign test with Holm correction over 21 pairs could have detected. Sentences there that read as equal accuracy now give the paired gap and the detectable gap, and the retrieval comparison states its size. No published pass rate, interval or cost changes.
- `rootcause resume <run-id>`: finish a crashed single-agent run from its log. A call with an intent row and no result is reported to the model as outcome unknown, never repeated.
- The MCP server's scenario lookup rejects `..`, which has the root as its parent and itself as its name, so `investigate_incident("..")` no longer loads scenarios from the directory above the root.
- A Claude Code plugin manifest (`.claude-plugin/`), a `ci-ok` summary job with a main-branch ruleset file (`.github/rulesets/main.json`, inactive until applied), and `scripts/smoke_anthropic.py` for one live scenario through the native provider.

- Read Vitest's `FAIL` file header as a failure line in the triage rules, so a JS spec path can name the commit (#75, `application/triage.py`).
- Monitor panel widened to 111 repositories (this one plus 110) across six languages, active once `MONITOR_TOKEN` exists (#76, `docs/monitor-repos.txt`).
- `rootcause openrca-rescore` and an adapter that runs and grades OpenRCA and RCAEval cases with each benchmark's own scoring, with the run pre-registered before any data was downloaded ([docs/external-rca-benchmarks.md](docs/external-rca-benchmarks.md), [docs/external-rca-prereg.md](docs/external-rca-prereg.md), #78).
- RCAEval RE2-TT results, from the registered analysis of committed rows: Sonnet 5.5, the primary arm, scores 46.7% service-level AC@1 (36.7% to 57.8%) on 90 cases, below the 0.69 of the best method in the paper. Haiku 5.5 scores 47.8%, and Fable 5.2, an exploratory arm added later with a $4 budget, 80.0%. The page lists all ten deviations and what was not run ([docs/external-rca-results.md](docs/external-rca-results.md)). Both loaders now thin metric series, and `openrca-rescore` reports "partial" as the leaderboard defines it.
- `rootcause calibrate`: certifies, by Learn then Test, which rules and which cheap-model confidence may answer with precision at least 1 - alpha with probability 1 - delta, from committed sweep rows, and replays the ladder as calibrated. On the 51 dev cases nothing is certified at alpha 0.05 or 0.10, so as calibrated every case goes to the strong model; `triage.STATES` and the default ladder are unchanged ([docs/conformal.md](docs/conformal.md), registered in [docs/conformal-prereg.md](docs/conformal-prereg.md)).

## 0.5.0

The first release meant for PyPI, as `rootcause-agent`. Published on 2026-12-17. 0.4.0 and 0.3.0 were never published, so 0.5.0 carries their sections below too.

- The free triage rules are held back: all four abstain, after the audit found none precise enough ([docs/rule-audit.md](docs/rule-audit.md)). At the `v0.4.0` tag they still answered.

- `rootcause loop propose` and `rootcause loop gate`: the rule lifecycle proposes a `triage.STATES` change from live precision under the stop rule, and the gate judges it once on the newest frozen test part (better, regression or insufficient), logging every look. `.github/workflows/loop.yml` opens the pull request and never edits main. Each ledger verdict now records the first rule's finding (deviation D6). On today's ledger: no change, insufficient n ([docs/loop.md](docs/loop.md)).
- `rootcause monitor freeze` turns a month's labelled live breaks into a dated, immutable case set in the benchmark's format (`benchmarks/live/YYYY-MM/`), split by repository into dev and test with a fixed seed. `.github/workflows/freeze.yml` opens a pull request with each month's set. Today's ledger has no labelled break, so no set exists yet ([docs/live-sets.md](docs/live-sets.md)).
- `rootcause demo` and the web page's recorded examples follow the held rules: where a rule fires and is set to abstain, they say so and grade the ladder's recorded answer from the committed sweep instead, with no model called. The demo adds one held-out case drawn with a fixed seed. The README leads with the ladder as the code runs it (94.9% balanced at $0.0344, exploratory) and keeps the pre-registered 91.3% at $0.0189 (`rootcause ladder --all-rules-answer`).
- The label miner keeps its own copy of the environment-error pattern, unchanged, so the `environment` rule can change without changing labels.
- `rootcause web`: paste a failed GitHub Actions run of a public repository, get a verdict. Free rules first; with an API key, a small model answers what they leave, under a per-address rate limit and a daily cap. `terraform/` deploys it to AWS Lambda (not yet deployed).
- `rootcause investigate --ask`: you approve or deny each rollback at the terminal.
- Fixed: `rootcause ci-triage` crashed with an IndexError on a run that failed before any job started, as an invalid workflow file does. It now says so and exits 1.
- Fixed: a failed job with no log, as when a self-hosted runner loses contact with GitHub, now gives its check-run annotations as error lines, so the environment rule can read them. A job named "... summary" that fails because another job failed counts as a gate. On 20 failed runs of a private iOS repository, the rules answered 2 instead of 1. No rules verdict changed on the 168 benchmark cases or the demo cases.
- Fixed: one failed `gh` call ended a monitor pass and lost its unsaved verdicts and their spend. Rows are now written as they are made, and one unreadable repository no longer fails the monitor workflow.
- Fixed: the native Anthropic provider asked Haiku 5.5 for a server-side fallback it does not have.
- With a `MONITOR_TOKEN`, the monitor watches this repository plus the 110 listed in `docs/monitor-repos.txt` by default (the eight-repository starter panel was the default before #76). A pass takes the newest breaks first and bounds how many it reads. CI builds both images and validates the Terraform.

## 0.4.0

Tagged `v0.4.0` on 2026-12-07 and never published: no GitHub release, nothing on PyPI. At that tag the free rules still answer, so 0.5.0 is the release to use. 0.3.0 was never tagged either.

- `rootcause demo`: three bundled cases with known answers (an incident, and two real CI failures from the held-out benchmark), graded, with no API key, no clone and no network. `uvx --from rootcause-agent rootcause demo` is the README quickstart. The cases were picked so each answer passes; the output says so and gives the held-out numbers.
- Fixed: the README and `docs/actions.md` pinned `@v0.3.0`, a tag that does not exist. They now pin `@v0.4.0`, which exists once this release is published.
- `marketplace/triage-action/`: a standalone copy of the triage action for a GitHub Marketplace listing. It installs a pinned `rootcause-agent` from PyPI. `docs/release.md` lists the PyPI, release and Marketplace steps.
- Fixed: `rootcause ci-triage` crashed (exit 1) when one failed job of a run had no log. `gh run view --log-failed` exits 1 on "log not found", for example for a job whose runner died. The tool now reads each failed job's log on its own and skips the ones with no log. Seen on a real failed run of a private iOS repository.
- The repository's own triage workflow sets `comment: "false"` explicitly.
- Fixed, found by `tests/test_crash_fuzz.py` (a crash at every logged event of a run): an MCP tool's `idempotent_hint` no longer makes it retry or re-run on resume (only the caller's read-only list does); resume recovers logged results only for the interrupted turn, so a reused tool id can no longer return another tool's result; `ToolExecutor` returns an error for a tool input that is not a JSON object instead of calling the tool with `{}`.
- `rootcause monitor run --provider ladder` with a daily spend cap, `--since` backfill, benchmark-case exclusion and per-verdict rung and cost; `rootcause monitor dashboard`; the pre-registered live comparison in `docs/monitor-live-prereg.md`.
- `scripts/audit_sheet.py` and `scripts/audit_score.py`, a blind 40-case audit of the CI labels with pre-registered kappa thresholds in `audit/PREREGISTRATION.md`.
- Rule scenarios authored so each brief rule decides one scenario, and the scored mutation run in `results/litmus/2026-12-05-loop.md`.
- `rootcause monitor run` and `rootcause monitor report`: online evals for the CI triage. A pass triages a deterministic sample of new failed runs and labels earlier verdicts once their branch goes green, with the benchmark's own labelling rules. Both go to an append-only JSONL ledger. The report compares the last 7 days with the 28 before them and gives each check as ok, alert or insufficient: labelled precision (alerts on a drop of at least 10 points with one-sided p < 0.05, and reports the detectable drop), abstention rate, lint flag rate, cost per verdict, and the label backlog. `.github/workflows/monitor.yml` runs it daily, keeps the ledger on the `monitor-ledger` branch and opens an issue on an alert. Simulations in `tests/test_monitor.py` check the alert's false-alarm rate and power. See `docs/monitor.md`.
- An `openai-compat` provider: one request per CI case to an OpenAI-compatible server (vLLM, ollama), for open and fine-tuned models. Cost is recorded as $0; wall time is kept.
- `finetune/`: a LoRA fine-tune of a small open model on the CI triage question, with a leakage-checked dataset builder (`scripts/ft_build_dataset.py`) and a pre-registered comparison against the base model (`finetune/PREREGISTRATION.md`). Run as leave-repository-out cross-validation of Qwen2.5-0.5B on CPU: balanced accuracy 39% to 55% over all 168 cases (paired gap +15.8, 95% interval +7.2 to +24.3), so fine-tuning helped by the registered rules. It does not beat blaming the head commit on single-commit cases (+8.3, -0.1 to +16.6), and the commit-count rule beats it on all cases. See `finetune/RESULTS.md`.

## 0.3.0

Held-out results (117 cases, 3 runs each, `results/sweeps/ci-test-2026-11-23/`): balanced accuracy is 97% for Opus 5.5, 96% for Sonnet 5.5, 86% for Haiku 5.5 with the cite line and 47% for the head commit. The ladder scores 90% at $0.019 per solved case against 98% at $0.204 for Opus alone: 8.5 points lower (p = 0.013, not significant after a Holm correction over 21 readings) for a cost 10.8 times lower. `readings/holm.md` gives the corrected table. Details in `docs/ci-benchmark.md`.

- `rootcause sweep` loads each case inside the concurrency gate. Before this, a sweep loaded every case before the first run and a 2,106-run sweep used about 12 GB of memory.

- A benchmark of real CI failures in `benchmarks/ci/`: 168 failed pull-request runs from 55 public Python repositories, each labelled as caused by the change under test (with the guilty commit) or not. Split by repository into dev (51 cases) and a held-out test set (117 cases). How the cases were mined and reviewed, and the review's limits, are in `benchmarks/ci/README.md`.
- Class grading for CI cases: an answer is judged on change against not change, and on the commit for a change. A `no_incident` answer counts as not caused by the change.
- `rootcause diff A B`: did B beat A, or is the gap noise. Pairs two result sets by case and reports the paired gap with a resampled interval, a sign test and the minimum detectable effect. Reads JSONL files or sweep configs; `--intersect`, `--cases`, `--class` and `--fail-on-regression` for CI.
- A `rules` provider: deterministic CI triage that answers only when a rule fires (environment error, docs-only change, one commit named by the failing lines, a minority of one matrix failing) and otherwise abstains. Free, no API key.
- Lints that flag a model's CI answer as likely wrong, and `rootcause ladder`, which replays a finished sweep as rules first, a cheap model where they abstain and a strong model where a lint flags the cheap answer. No model calls.
- `rootcause ci-triage` writes a short verdict: what failed, whether the change under test likely caused it and which commit, the log lines behind it, and a footer naming the provider and the rule. With the rules provider, a run no rule covers says so. Text from the log, a commit or a model can't close a code block or mention anyone in a comment.
- Corrected two one-line notes in `benchmarks/ci/verdicts.csv` (labels unchanged): the sentry-python pair crashed in coverage's data file, and the cibuildwheel pair hit a Windows permission error moving a downloaded wheel into a cache. `labels.csv` records each repository's licence as read from its licence file, where GitHub reported none.
- `docs/ci-benchmark.md`: the CI benchmark write-up. The README leads with it.
- `ci-triage` no longer crashes when `gh` finds no pull request for a run; the tested commit is then the only suspect. Among pull requests that share a branch name, it takes the one at the tested commit.
- Two new actions, documented in `docs/actions.md`. `OrenSegal/rootcause/triage` triages a failed run from a `workflow_run` workflow, read-only by default, with an opt-in pull-request comment. `OrenSegal/rootcause/diff` runs `rootcause diff` on two result files and fails the job on a regression. The root action (the eval gate) is unchanged.
- Releases publish to PyPI from `.github/workflows/release.yml` through trusted publishing.
- Claude Code stream lines over 64 KB are read whole; a 200-line CI log result used to crash the run.
- README cut to the findings, how grading works and how the agent is built; the full results and limitations moved verbatim to `docs/results.md`. Removed the never-dispatched Azure deploy (`deploy/azure/`, its workflow) and the week-1 `docs/AUDIT.md`; its one standing rule is decision 6 in `docs/decisions.md`.
- The distribution is named `rootcause-agent` (the PyPI name `rootcause` belongs to another project). The import package and the `rootcause` command are unchanged; `[tool.uv.build-backend] module-name` tells `uv_build` so. A built wheel is `rootcause_agent-<version>` with the `rootcause/` package inside.
- An externally sourced held-out set: eight incidents adapted from public postmortems (`scenarios-external/`, `scripts/author_external.py`), truths pre-registered in f5417b1 before any run. Haiku 5.5 passes 50% (cluster-bootstrap CI 21% to 79%) against 77% on the main suite; 24 Haiku runs (48 with the heuristic) in `results/sweeps/external-heldout-2026-11-07/`.
- `scripts/resample_gaps.py` prints each model setting's intraclass correlation, effective number of runs and interval width against Wilson, and gives loop minus LangGraph its minimum detectable effect. README gains a Limitations section and a mermaid component diagram; `docs/decisions.md` records five design decisions with evidence. The Azure deploy README says it has never been run.
- Sweep intervals resample scenarios (cluster bootstrap, seeded) instead of a Wilson interval over runs, which treated repeats of one scenario as independent; committed reports regenerated, only the intervals changed. `scripts/resample_gaps.py` adds strict-grader paired gaps with sd, minimum detectable effect, sign tests and Holm correction, and the README now states accuracy differences as unresolved below about 13 to 19 points.
- Eight rule scenarios (026 to 033), accepted services in the truth with `--strict-service` for the old grade, a held-out split in sweep files and the report, and a required search step. A 72-run sweep of them is in `results/sweeps/rule-suite-2026-11-05/`; mutation-testing the retrieval brief with them killed 2 of 14 mutants, both through the search requirement (`results/litmus/2026-11-06-rule-suite.md`).

## 0.2.0 (2026-11-02)

- Fixed the GitHub Action, the approval gate and resume (d3c2545). The telemetry MCP server takes rollback as an explicit option and is read-only by default over stdio; the loop gates on its own list of read-only tools instead of server hints.
- Added a Haiku 5.5 sweep of the hand-written loop, 75 runs (`results/sweeps/loop-haiku-2026-10-26/`).
- Rewrote README claims about the grader and sweep results to match the committed result files.

## 0.1.0

- First tagged version: agent loop, MCP telemetry tools, approval gate, SQLite event log, orchestrator with workers, retrieval over postmortems, OpenTelemetry traces, 25 scenarios, sweeps and reports, GitHub Action.
