# RCAEval RE2-TT: results

Registration: [external-rca-prereg.md](external-rca-prereg.md). Dataset, scoring and published numbers: [external-rca-benchmarks.md](external-rca-benchmarks.md). No model was called to write this page. Every number about our runs is read from the rows in `results/external/`.

## Question

On RCAEval RE2-TT, how does the agent's service-level AC@1 compare with the published baselines in Table 6 of [arXiv 2412.17015](https://arxiv.org/abs/2412.17015)? The best there is multi-source BARO, at 0.69.

RE2-TT is 90 injected faults in the Train Ticket system, labelled by the benchmark's authors. AC@1 is the share of cases where the first service named is the faulty one.

## Result: below the best published method

The primary arm, Sonnet 5.5 at high effort, named the faulty service in 42 of 90 cases: **46.7%, 95% interval 36.7% to 57.8%**. The whole interval is under 69%, so by the registered rule the agent is **below** multi-source BARO. It is also below the other two registered references, metric BARO (0.67) and TraceRCA (0.66).

| arm | role | AC@1 (95% CI) | right | wrong | out of budget | harness error | cost per case | cost per solved |
|---|---|---|---|---|---|---|---|---|
| Sonnet 5.5, high | primary (D6) | 46.7% (36.7% to 57.8%) | 42 | 16 | 32 | 0 | $1.04 | $2.23 |
| Opus 5.5, high | secondary (D6) | 52.2% (42.2% to 62.2%) | 47 | 3 | 40 | 0 | $1.36 | $2.61 |
| Haiku 5.5, medium | registered cheap arm | 47.8% (37.8% to 57.8%) | 43 | 47 | 0 | 0 | $0.19 | $0.41 |
| Fable 5.2, high, $4 budget | exploratory (D9) | 80.0% (71.1% to 87.8%) | 72 | 0 | 17 | 1 | $4.73 | $5.91 |
| `heuristic` | floor | 0.0% (0.0% to 4.1%) | 0 | 90 | 0 | 0 | $0.00 | n/a |
| `rules` | floor | 0.0% (0.0% to 4.1%) | 0 | 90 | 0 | 0 | $0.00 | n/a |

- **Sonnet replaced Opus as the primary arm** (D6) when the Opus run had finished 87 of 90 cases, before any result was read. The answer is "below" with either.
- **Opus and Haiku read the same way.** Both are also below all three references.
- **These three arms do not differ detectably.** Sonnet minus Opus is -5.6 points (-17.8 to +6.7), sign test p = 0.487. Haiku minus Sonnet is +1.1 (-10.0 to +12.2), p = 1.000, and Haiku minus Opus is -4.4 (-17.8 to +8.9), p = 0.618. With 90 cases the design detects a gap of about 16 to 19 points.
- **Many misses are runs that hit the $1 budget before answering**: 32 of Sonnet's 48 misses and 40 of Opus's 43. The budget was registered, so they count as misses. They are not harness errors: these arms had none, and the 5% stop rule did not apply. What a larger budget would score for these two models was not measured. Haiku never ran out: it answered every case and got 47 wrong. A rate over the answered runs only was not registered and cannot be set beside Table 6.
- **The floors score 0, as the registration expected.** `rules` gives no answer, which the table counts as wrong.

### Fable 5.2, exploratory

Fable named the faulty service in 72 of 90 cases, and its interval starts above 69%. That does not change the registered answer. The arm was added after the Sonnet and Opus results were public, with a $4 budget where the others had $1 (D9), and like every model here it may have seen this public benchmark in training. It is a lead to test, not a confirmed win over BARO.

- **It is ahead of the other three arms on the same cases**: +33.3 points on Sonnet (+22.2 to +44.4), +27.8 on Opus (+15.6 to +40.0) and +32.2 on Haiku (+21.1 to +43.3), all p < 0.001.
- **The budget may explain part of the gap.** All 72 of its answers were right, and 17 of its 18 misses ran out of budget. Opus shows the same pattern at $1: 47 of its 50 answers were right. This run cannot say how much of the gap is the model and how much is the room to finish.
- **It costs the most.** $4.73 per case is about 4.6 times Sonnet and 24 times Haiku.
- **One run is a harness error, counted as a miss.** Its telemetry requests overran the model's one-million-token context. It was not retried (D10). A second case stopped at a usage limit before any answer and was run again.

The interval resamples cases, as registered, with one run per case. RE2 repeats each pairing of fault and service three times, so the 90 cases are not fully independent and the true interval may be wider.

Costs are list-price estimates from recorded token counts, not billed spend. The budget is checked between model turns, and one turn can cost several dollars when it reads a lot of telemetry. A run can therefore answer after passing its cap: 47 of Fable's 72 answers cost more than $4. That is why the mean is above the cap for Sonnet, Opus and Fable. The four model arms cost $659.37 in all.

## The pass rate is AC@1

- **Same rule.** Upstream takes the text before the first `_`, drops `-db`, and compares the first service in the ranking with the label (`RCAEval/benchmark/scoring.py` and `evaluation.py`, read again on 2026-12-21). `rcaeval_service_hit` does the same to our one answer. In all 540 rows, `passed`, the benchmark score and the exact service match agree.
- **Same denominator as BARO.** Table 6 averages six fault types of 15 cases each. Multi-source BARO's six values are 7, 14, 15, 9, 7 and 10 cases of 15, which is 62 of 90, or 0.69. TraceRCA's values are not fifteenths, so its 0.66 appears to cover fewer cases.
- **One difference, which affects only Fable.** Upstream's `main.py` skips cases that end in an error. We count them as misses. There was one, in the Fable arm.
- **Limit.** The rows keep whether the service matched, not which service was named, so a reader can recount the passes but not regrade the answers.

## What makes the comparison uneven

All but the last were registered before the runs. They are reported, not corrected for.

- The agent reads the case through fixed tools that cap their output, and its metric series are thinned (D1). The time window is the same as upstream's default, twenty minutes.
- Log level is not in the dataset. It is inferred from the message text.
- The models are newer than the published methods and of a different kind. Table 6 has no language-model agent.
- Harness errors count as misses here and are skipped upstream.
- The benchmark has been public since 2024, so any of these models may have seen it in training. Case names are hashed, but the alert gives the real injection time. This was not registered and cannot be ruled out from the rows.

## Deviations

All ten are written out in the [registration](external-rca-prereg.md#deviations), in the order they were made: D1 to D7 on 2026-12-11, D8 to D10 on 2026-12-22.

| | what changed | effect on RE2-TT |
|---|---|---|
| D1 | Metric series are thinned to at most 120 points, each the mean of its bucket. On the RE2-OB pilot, 2 of 5 runs had overrun the model's context. | Applies to every run here. It can blunt a spike one sample long. |
| D2 | One RE2-TT case was loaded and its structure read before the primary run. No model ran on it and no code changed because of it. | Disclosure only. |
| D3 | RE2-OB has 91 cases, not 90. | None. RE2-TT has 90. |
| D4 | OpenRCA's "partial" is the share of queries scoring between 0 and 1, not the mean score. | None. |
| D5 | An OpenRCA span whose parent is outside the data counts as a root. | None. The RCAEval loader was not changed. |
| D6 | Sonnet 5.5 replaced Opus 5.5 as the primary arm, to spare a usage limit. The Opus run had finished 87 of 90 cases, and its results had not been read. | Decides which row is primary. Both are reported and both read "below". |
| D7 | After the OpenRCA pilot, the series of one service share a budget of 1,500 points, and the OpenRCA prompt says the JSON answer is required. | The registration says RE2 is effectively unchanged, because its services have few series each. The rows alone cannot confirm it. |
| D8 | The remaining runs go one case at a time, are saved as they finish and stop at the first harness error. | Haiku and Fable ran this way. It was written before the Haiku run and committed about ten minutes after that run began. |
| D9 | Fable 5.2 was added as an exploratory arm. Its $4 budget was set from five pilot cases on RE2-OB. | Adds one row that answers no registered question. |
| D10 | Only a usage limit is retried. Any other harness error stands as a miss. Written when Fable had finished 42 cases, with no score read. | One Fable case is a miss, and one was run again. |

## What was not run

- **OpenRCA.** No scored run is committed for any provider, so the registration's first question is still open. The 100 sampled case ids and the pilot rows are committed. Pilot rows are not results.
- **Fable at $1, or Sonnet and Opus at $4.** Either would separate the model from its budget.
- **The case-by-case comparison with RCA-Agent**, which needs the OpenRCA runs.
- Repeats were out of scope, so nothing here says how much a second run would move.

## Recompute

```bash
uv run python -c "
import sys
from pathlib import Path
from rootcause.application.evals import SuiteReport, benchmark_line
for path in sys.argv[1:]:
    print(path, benchmark_line(SuiteReport.model_validate_json(Path(path).read_text()).grades))
" results/external/rcaeval-re2tt-*.json
uv run rootcause diff results/external/rcaeval-re2tt-opus.jsonl results/external/rcaeval-re2tt-sonnet.jsonl
# diff leaves harness errors out, so Fable's one is turned into the miss it counts as here
sed 's/"error":true/"error":false/' results/external/rcaeval-re2tt-fable.jsonl > /tmp/fable.jsonl
for arm in sonnet opus haiku; do uv run rootcause diff results/external/rcaeval-re2tt-$arm.jsonl /tmp/fable.jsonl; done
for arm in sonnet opus; do uv run rootcause diff results/external/rcaeval-re2tt-$arm.jsonl results/external/rcaeval-re2tt-haiku.jsonl; done
```

## Data and licence

RCAEval is by Pham et al., "RCAEval: A Benchmark for Root Cause Analysis of Microservice Systems with Telemetry Data" (arXiv 2412.17015). The data is [Zenodo record 14590730](https://zenodo.org/records/14590730), marked CC-BY-4.0 there and MIT in the project's README and on Hugging Face. Both allow this use. The rows here hold hashed case ids, grades, token counts and costs. No telemetry file and no labels from either benchmark are committed. The files under `tests/fixtures/` are hand-made to upstream's column layouts, and some OpenRCA rows follow the samples printed in its MIT-licensed prompt files. OpenRCA states no separate licence for its data.
