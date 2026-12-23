# Pre-registration: OpenRCA and RCAEval

Registered on 2026-12-11, before any benchmark data was downloaded and before any run on it. Do not change this file after the first run on real data; add deviations at the end with a date. Facts about both benchmarks, and how the harness maps them, are in [external-rca-benchmarks.md](external-rca-benchmarks.md).

## Questions

1. On OpenRCA, is the agent's correct rate above, below or level with the best published result, RCA-Agent on Claude 3.5 Sonnet at 11.34%?
2. On RCAEval RE2-TT, how does the agent's service-level AC@1 compare with the published baselines in Table 6 of arXiv 2412.17015 (best: multi-source BARO at 0.69)?

## Gates, run before any model (free)

- **G1, the scoring port.** Re-score the four archived RCA-Agent (Claude) prediction files, `rca/archive/agent-*.csv` in microsoft/OpenRCA, against the matching `query.csv` files: `rootcause openrca-rescore -p agent-Bank.csv -q Bank/query.csv -p ... -q ...` (pairs as in upstream's README). They must give 11.34% correct and 17.31% partial. If they do not, no model run happens until the port is fixed. Needs the archive files and the four `query.csv` files.
- **G2, loading.** `eval-external openrca DATA --list` must list 335 cases and `eval-external rcaeval RE2-TT --list` 90. Every OpenRCA row must pass the row-alignment check.
- **G3, the floors.** heuristic and rules run over every case of both sets with no harness error. Both are expected to score 0 (see the differences listed in the benchmark doc).
- **G4, what the agent can reach.** For each OpenRCA system with traces, at least one case has a root span (`search_traces` lists only spans with no parent; Bank's parent ids may never be empty). Record the alert's length per system (Market lists every series key) and the load time and peak memory of one Market case. A failure here is fixed on the pilot set below before any scored run.

## Cases

- **OpenRCA.** Free providers: all 335 queries (Bank, Telecom, Market cloudbed-1 and cloudbed-2). Model runs: 100 queries drawn with `--sample 100 --seed 20261211` over all 335 ids. Their ids are printed with `--list` and committed before the first model run.
- **RCAEval.** All 90 RE2-TT cases, the only set with published numbers. Other RCAEval sets are out of scope for this registration.

One run per case for every provider. Repeats are out of scope.

**Pilot set.** The first model contact happens here, not on scored cases: whether models put the JSON in the summary, how long runs take, what they cost. OpenRCA: `--sample 10 --seed 1`, minus any id that is also in the scored sample of 100. RCAEval: 5 cases of RE2-OB drawn with `--sample 5 --seed 1`. Harness and prompt fixes are made only from pilot runs. Pilot rows are kept apart and never reported as results.

## Providers

- `heuristic` and `rules`: the floors.
- `claude-code-loop` (the hand-written loop, each turn through Claude Code) with `--model claude-opus-5-5 --effort high`, and with `--model claude-haiku-5-5 --effort medium`. Budget `--budget-usd 1.0` per case.

No other provider or model is run under this registration.

## Commands

```bash
uv run rootcause eval-external openrca DATA/OpenRCA --sample 100 --seed 20261211 --list > results/external/openrca-sample.txt
uv run rootcause eval-external openrca DATA/OpenRCA --provider heuristic --runs-out results/external/openrca-heuristic.jsonl --json-out results/external/openrca-heuristic.json
uv run rootcause eval-external openrca DATA/OpenRCA --sample 100 --seed 20261211 --provider claude-code-loop \
  --model claude-opus-5-5 --effort high --budget-usd 1.0 \
  --runs-out results/external/openrca-opus.jsonl --json-out results/external/openrca-opus.json
uv run rootcause eval-external rcaeval DATA/RE2/RE2-TT --provider claude-code-loop \
  --model claude-opus-5-5 --effort high --budget-usd 1.0 \
  --runs-out results/external/rcaeval-re2tt-opus.jsonl --json-out results/external/rcaeval-re2tt-opus.json
```

The same with `rules`, and with Haiku, give the remaining rows.

## Metrics

- **OpenRCA, primary:** correct, the share of selected queries scoring 1.0 under upstream's `evaluate()`, every case counted and a harness error counted as a miss. This is the leaderboard's "correct" column. **Secondary:** partial (mean score).
- **RCAEval, primary:** service-level AC@1 over the 90 cases, a harness error counted as a miss. Avg@5 is not reported as a comparison: one answer is a one-item ranking, so its Avg@5 equals its AC@1 and would understate a ranked method's.
- Both are printed by `eval-external` on the line "Benchmark score over all N case(s)", with a 95% interval that resamples cases (`application/stats.cluster_bootstrap`).

## Analysis

- **Against a published number.** The published values are points with no per-case rows. The reading is: **above** if the interval's lower end is above the published value, **below** if its upper end is below it, otherwise **no detectable difference**. OpenRCA reference: 11.34%. RCAEval references: multi-source BARO 0.69, metric BARO 0.67, TraceRCA 0.66 (Table 6, AVERAGE AC@1).
- **The OpenRCA sample** covers 100 of 335 queries and the published value covers all 335, so that comparison also carries the sampling error the interval shows. It is reported as such. Near 11% correct, n = 100 gives an interval of roughly 6 points either side, so only a gap larger than that will read as above or below.
- **Between our own providers.** `rootcause diff A.jsonl B.jsonl` on the `--runs-out` files: the paired bootstrap plus sign test already used in this repo. Note that `diff` drops harness errors from its rates.
- **Against RCA-Agent case by case.** Only if the archive files pass G1: their per-query scores, turned into the same row format, are diffed against ours on the sampled queries. Exploratory.

## What makes the comparison uneven

These are reported next to every number, not corrected for:

- RCA-Agent read every day of telemetry with Python in a sandbox. Our agent sees one hour (OpenRCA) or twenty minutes (RCAEval) through fixed tools that cap their output.
- Both get the same candidate components and reasons for OpenRCA, from upstream's prompt files. RCA-Agent's were grouped by node, pod and service and came with upstream's schema and clarification text; ours are flat lists without that text.
- Log level is inferred from message text, and OpenRCA span durations are unconverted.
- The models differ in date and kind from the published ones.
- Harness errors count as misses here. OpenRCA's evaluator does the same; RCAEval's `main.py`, behind Table 6, skips errored cases.

## Stop rules

- G1 fails: no model run.
- More than 5% of a run's cases end in a harness error: fix the cause, rerun the whole set, and report both runs.

## Deviations

### 2026-12-11, D1: metric series thinned to 120 points (both benchmarks)

Found on the RE2-OB pilot (5 cases, `--sample 5 --seed 1`, Haiku, medium) before any scored run. RE2 metrics are one sample a second, so a 20-minute window is 1200 points per series, and `query_metrics` returned every point. Two of five runs ended in a harness error: "Prompt is too long ... ~1,160,655 tokens (limit 1,000,000)" after 12 to 14 tool calls. Pilot v1 rows are kept in `results/external/pilot/rcaeval-re2ob-haiku-v1-unthinned.*` (2 errors of 5, 40% with errors counted as misses).

Change: each metric series is cut to at most 120 points, each the mean of equal consecutive buckets, stamped at the bucket's first time (`MAX_POINTS`, `_thin` in `src/rootcause/adapters/rca_benchmarks.py`, with a test). It applies to both loaders; OpenRCA's hour of 60-second samples is under the cap for most series. Averaging can blunt a one-sample spike.

Pilot v2 with the change, same 5 cases: no harness errors, 4 of 5 correct (`rcaeval-re2ob-haiku-v2.*`). This is a pilot reading and is not reported as a result. The value 120 was chosen once, not tuned on more than these two runs, and is frozen from here: no further harness change before the RE2-TT run.

### 2026-12-11, D2: RE2-TT looked at before the primary run (disclosure)

To check the loader on RE2-TT, one case (`ts-auth-service_mem/1`) was loaded and its structure read: 90 cases (G2 count met), 339 metric series, trace service names match the metric services, and `search_traces("ts-ui-dashboard")`, the alerted service, returns no root spans (its spans have parents outside the data), while other services have roots. No model ran on it and no code was changed because of it. The agent has to page other services for traces.

### 2026-12-11, D3: RE2-OB has 91 cases, not 90

`eval-external rcaeval RE2-OB --list` gives 91 cases; the count of `inject_time.txt` files agrees. The benchmark doc's per-system figure is wrong for RE2-OB. RE2-TT has 90.

### 2026-12-11, D4: "partial" is the share scoring strictly between 0 and 1, not the mean score

G1 run on the four archived RCA-Agent files and the four `query.csv` files: 335 queries, correct 38 (**11.34%**, matches). The port reproduces the archive's own per-row `score` column on every row (differences only where the archive keeps 1/3 and the port rounds to 0.33, as upstream's `evaluate()` does). The mean score is 19.02%, not 17.31%. The leaderboard's 17.31% is the 58 queries scoring in (0, 1) out of 335 (58/335 = 17.313%). So the secondary metric "partial (mean score)" in this file's Metrics section is corrected to that share; the mean score is still printed beside it. No model run had happened on OpenRCA. G1 passes.

### 2026-12-11, D5: G4 on OpenRCA (read on one case per system, sample members)

- Bank, `openrca-bank-001`: **no root spans** (705,129 spans, 0 parentless): the gateway spans' `parent_id` is an id that is no span in the files (e.g. `369-bcou-dle-way1-...@0824-...`). Fix: an OpenRCA span whose parent is not among the loaded spans counts as a root (`_roots_from_orphans`, with a test). After it, the same case has 4,790 roots. RCAEval is not changed.
- Market cloudbed-1, `openrca-cloudbed-2`: 16,777 roots of 366,386 spans; alert 14,114 characters (Market lists every series key); load 214 s, peak memory 1.17 GB (measured while another run was using the machine).
- Telecom, `openrca-telecom-001`: 32,033 roots of 1,857,948 spans; alert 1,787 characters; load 86 s, peak 2.35 GB. Bank alert 1,436 characters, load 75 s, peak 1.04 GB.
- `record.csv` headers: Bank `level,component,timestamp,datetime,reason`; Market `timestamp,level,component,reason,datetime`; Telecom `level,reason,component,timestamp,datetime`. No `description` column. The loader reads by name, so order does not matter.
- Each OpenRCA case therefore takes 1.5 to 3.5 minutes to load before the model starts.

### 2026-12-11 19:35 EST, D6: Sonnet 5.5 replaces Opus 5.5 as the strong arm for runs not yet started

Reason: owner instruction, to spare the Claude subscription's usage limit. Decided at 19:35 EST on 2026-12-11, before any scored result had been read (the RE2-TT Opus run was unread: only the count of finished cases was looked at, 87 of 90).

Change: every run not yet started uses `--model claude-sonnet-5-5 --effort high --budget-usd 1.0` where the registration says `claude-opus-5-5`. This covers the OpenRCA sample of 100 and the RE2-TT primary. Haiku (`claude-haiku-5-5`, medium) stays as the cheap arm. The Opus run on RE2-TT, started before this decision and over half done, is let finish and is reported as a **secondary arm**, labelled as such. The primary RE2-TT reading is the Sonnet run. Everything else in this registration is unchanged. Models differ from the published ones either way (see "What makes the comparison uneven").

### 2026-12-11, D7: OpenRCA pilot findings (Haiku, medium, the 7 pilot queries outside the scored sample)

Pilot v1 (rows kept as `results/external/pilot/openrca-haiku-v1.*`): 2 of 3 Bank runs ended in a harness error, "Prompt is too long" (~1.37M and ~1.64M tokens): Bank has hundreds of series per service and one `query_metrics` call returns all of them. One Market answer had no JSON in the summary, which scores 0. Changes, made on the pilot only: (1) a service's series share a budget of 1,500 points (at least 12 points per series, at most 120), in `_metrics`; RCAEval services have a handful of series each and keep 120, so the RE2 loader is effectively unchanged and the running RE2-TT run is not affected; (2) the answer prompt now says the summary must contain the JSON and that an answer without it scores 0. Pilot v2 (`openrca-haiku-v2.*`): no harness errors, 6 answered and 1 no-answer, 0 of 7 correct. Pilot rows are not results. Both settings are frozen before the scored OpenRCA run.

### 2026-12-22, D8: how the remaining runs are executed

Written before any scored model call on OpenRCA and before the Haiku run on RE2-TT. What is left of the registration: the OpenRCA floors, the OpenRCA sample of 100 with Sonnet 5.5 (high, per D6) and Haiku 5.5 (medium), and Haiku on RE2-TT.

- `eval-external` writes its rows only after the last case and grades a failed model call as a harness error, so a usage limit in the middle of a run would become a string of misses. These runs therefore go one case at a time through the same `run_cases`, with the same loader, provider and budget, save each case as it finishes, and stop at the first harness error. The cause is fixed and the run continues from the case that failed. Every harness error is counted and reported, and the 5% stop rule is applied to that count.
- Until an arm finishes, only its case count, error count, served model and cost are looked at.
- The code is `main` at 954db97. The runs of 2026-12-11 used 0231def. Between them the RCA loaders, the prompts and the Claude Code provider are unchanged; the differences in the agent's path are comments. The Claude Code CLI is 2.1.354.

### 2026-12-22, D9: Fable 5.2 added as an exploratory arm

The registration allows no other model. The owner asked for Fable on 2026-12-22, after the Sonnet and Opus readings on RE2-TT were published, so this arm is **exploratory** and answers neither registered question. It runs `claude-fable-5-2` at high effort on the same RE2-TT cases and the same OpenRCA sample. Its price was added to the harness, which the budget check needs. Its budget is set from the cost of pilot cases only (RE2-OB, `--sample 5 --seed 1`), before any scored Fable run, and is written below.

Fable budget, set 2026-12-22 after the pilot and before any scored Fable run: `--budget-usd 4.0`. The five pilot cases cost $2.57 to $3.06 each, so at the registered $1 every one would have stopped before answering. Fable 5.2's list prices for input, output and cache writes are four times Sonnet 5.5's, so $4 gives it about the tokens $1 gives Sonnet. Its rate is therefore not a comparison at equal cost, and is reported with its cost per case. Pilot rows are not results.

### 2026-12-22, D10: which harness errors are retried (narrows D8)

Written when the Fable arm on RE2-TT had stopped at 42 finished cases of 90, with no pass or fail read. One case had failed with "Prompt is too long" (about 1.08M tokens against a limit of 1M) and one with "You've hit your weekly limit".

D8 says a run continues from the case that failed. That holds only for a usage limit, where the model gave no answer. Any other harness error, the context overrun included, is kept as the case's result and counts as a miss, as the registration's metrics say. It is not retried and the harness is not changed for it, because the loaders are frozen (D1, D7) and a retry would give that case a second chance the others did not get. More than 5% of such errors in an arm still triggers the registered stop rule. This applies to every arm still running or not yet started. The Haiku arm on RE2-TT had no harness error.

### 2026-12-22, D11: OpenRCA is read from one-hour cuts, and 15 cases have no telemetry in our copy

Written with both OpenRCA floors at 153 of 335 cases, before any scored model call on OpenRCA and with no score read.

- **Cuts.** The loader reads a whole day of files to keep one hour (200 seconds a case at the median). The rows of each case's hour were copied once, byte for byte and in order, under the same folder and file names, and the unchanged loader reads those. On 11 cases across the four systems, the alert, logs, metrics and spans loaded from the cut equal those loaded from the full files (SHA-256 over every record). For all 335 cases the same files exist with the same header. The remaining floor cases and every OpenRCA model run use the cuts.
- **Missing days.** Our copy has no Telecom folder for 2020-05-23, 24, 25 or 29, so 15 Telecom cases (010 to 021 and 039 to 041) load with no telemetry. The archived RCA-Agent answers some of them correctly, so upstream has those days. None of the 15 is in the scored sample of 100. The floors are reported over all 335 cases and over the 320 with telemetry.
- **Order.** Haiku and Sonnet run on each case from one load, then Fable. The budgets, efforts and sample are unchanged.
