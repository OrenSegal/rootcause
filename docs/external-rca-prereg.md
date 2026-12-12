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
