### Ladder: rules, then haiku-5.5-high-cite, then opus-5.5-high-cite on lint flags

| arm | runs | answered | change | not_change | balanced | pooled | spent | cost per solved |
|---|---|---|---|---|---|---|---|---|
| rules | 351 | 231 | 48% | 74% | 61% | 56% | $0.0000 | $0.0000 |
| haiku-5.5-high-cite | 351 | 351 | 79% | 93% | 86% | 84% | $3.6370 | $0.0124 |
| opus-5.5-high-cite | 351 | 351 | 100% | 95% | 97% | 98% | $70.3191 | $0.2038 |
| ladder | 351 | 351 | 87% | 96% | 91% | 90% | $5.9499 | $0.0189 |

Ladder rungs: rules answered 231, haiku-5.5-high-cite kept 96, escalated to opus-5.5-high-cite 24. Escalation lints: change_without_commit, plus a cheap run with no answer.
Answered counts answers given (a rules abstention or a model run with no answer is not one). Cost per solved is spend over passes.

| rule | answered | passed |
|---|---|---|
| abstain | 40 | 0 |
| environment | 3 | 3 |
| matrix_minority | 35 | 25 |
| one_commit_named | 39 | 38 |

#### Lints on every answer

| model | lint | answers | wrong | flagged | flagged wrong | precision | recall |
|---|---|---|---|---|---|---|---|
| haiku-5.5-high-cite | blamed_commit_unnamed | 351 | 57 | 143 | 44 | 31% | 77% |
| haiku-5.5-high-cite | change_without_commit | 351 | 57 | 40 | 40 | 100% | 70% |
| haiku-5.5-high-cite | no_failed_job_log_query | 351 | 57 | 0 | 0 | n/a | 0% |
| haiku-5.5-high-cite | low_confidence | 351 | 57 | 61 | 16 | 26% | 28% |
| haiku-5.5-high-cite | not_change_but_matrix_wide | 351 | 57 | 1 | 1 | 100% | 2% |
| haiku-5.5-high-cite | disagrees_with_rule | 351 | 57 | 60 | 31 | 52% | 54% |
| opus-5.5-high-cite | blamed_commit_unnamed | 351 | 6 | 129 | 6 | 5% | 100% |
| opus-5.5-high-cite | change_without_commit | 351 | 6 | 3 | 3 | 100% | 50% |
| opus-5.5-high-cite | no_failed_job_log_query | 351 | 6 | 0 | 0 | n/a | 0% |
| opus-5.5-high-cite | low_confidence | 351 | 6 | 0 | 0 | n/a | 0% |
| opus-5.5-high-cite | not_change_but_matrix_wide | 351 | 6 | 0 | 0 | n/a | 0% |
| opus-5.5-high-cite | disagrees_with_rule | 351 | 6 | 36 | 3 | 8% | 50% |

#### Lints on answers where the rules abstained

| model | lint | answers | wrong | flagged | flagged wrong | precision | recall |
|---|---|---|---|---|---|---|---|
| haiku-5.5-high-cite | blamed_commit_unnamed | 120 | 25 | 97 | 24 | 25% | 96% |
| haiku-5.5-high-cite | change_without_commit | 120 | 25 | 24 | 24 | 100% | 96% |
| haiku-5.5-high-cite | no_failed_job_log_query | 120 | 25 | 0 | 0 | n/a | 0% |
| haiku-5.5-high-cite | low_confidence | 120 | 25 | 11 | 4 | 36% | 16% |
| haiku-5.5-high-cite | not_change_but_matrix_wide | 120 | 25 | 0 | 0 | n/a | 0% |
| haiku-5.5-high-cite | disagrees_with_rule | 120 | 25 | 0 | 0 | n/a | 0% |
| opus-5.5-high-cite | blamed_commit_unnamed | 120 | 3 | 96 | 3 | 3% | 100% |
| opus-5.5-high-cite | change_without_commit | 120 | 3 | 3 | 3 | 100% | 100% |
| opus-5.5-high-cite | no_failed_job_log_query | 120 | 3 | 0 | 0 | n/a | 0% |
| opus-5.5-high-cite | low_confidence | 120 | 3 | 0 | 0 | n/a | 0% |
| opus-5.5-high-cite | not_change_but_matrix_wide | 120 | 3 | 0 | 0 | n/a | 0% |
| opus-5.5-high-cite | disagrees_with_rule | 120 | 3 | 0 | 0 | n/a | 0% |

wrote 351 runs to results/sweeps/ci-test-2026-11-23/readings/ladder.jsonl
| A | results/sweeps/ci-test-2026-11-23:opus-5.5-high-cite | 351 | 98.3% (95.7% to 100.0%) | $0.2038 |
| B | results/sweeps/ci-test-2026-11-23/readings/ladder.jsonl | 351 | 89.7% (84.3% to 94.9%) | $0.0189 |
- Paired gap, B minus A: -8.5 points (-14.2 to -3.1), cases resampled with the same draw for both sides.
- Sign test: B better on 2 cases, A better on 12, 103 tied; two-sided p = 0.013.
**Verdict: A is better: B is a regression.**
| A | results/sweeps/ci-test-2026-11-23:opus-5.5-high-cite | 288 | 97.9% (94.8% to 100.0%) | $0.1972 |
| B | results/sweeps/ci-test-2026-11-23/readings/ladder.jsonl | 288 | 90.6% (84.7% to 95.8%) | $0.0227 |
- Paired gap, B minus A: -7.3 points (-13.5 to -1.4), cases resampled with the same draw for both sides.
- Sign test: B better on 2 cases, A better on 9, 85 tied; two-sided p = 0.065.
**Verdict: no detectable difference. This design detects a gap of about 8.7 points. The observed -7.3 would need about 136 cases to be detectable.**
