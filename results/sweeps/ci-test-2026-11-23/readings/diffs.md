## heuristic vs rules, all

### B minus A over 117 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | results/sweeps/ci-test-2026-11-23:heuristic | 351 | 63.2% (54.7% to 71.8%) | $0.0000 |
| B | results/sweeps/ci-test-2026-11-23:rules | 351 | 56.4% (47.9% to 65.0%) | $0.0000 |

- Paired gap, B minus A: -6.8 points (-20.5 to +7.7), cases resampled with the same draw for both sides.
- Sign test: B better on 32 cases, A better on 40, 45 tied; two-sided p = 0.410.
- Minimum detectable effect at 80% power (paired t, 117 cases): 20.5 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: no detectable difference. This design detects a gap of about 20.5 points. The observed -6.8 would need about 1035 cases to be detectable.**


## heuristic vs rules, not_change

### B minus A over 38 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | results/sweeps/ci-test-2026-11-23:heuristic | 114 | 0.0% (0.0% to 9.2%) | n/a |
| B | results/sweeps/ci-test-2026-11-23:rules | 114 | 73.7% (57.9% to 86.8%) | $0.0000 |

- Paired gap, B minus A: +73.7 points (+57.9 to +86.8), cases resampled with the same draw for both sides.
- Sign test: B better on 28 cases, A better on 0, 10 tied; two-sided p = 0.000.
- Minimum detectable effect at 80% power (paired t, 38 cases): 20.8 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: B is better.**


## heuristic vs rules, single-commit

### B minus A over 96 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | results/sweeps/ci-test-2026-11-23:heuristic | 288 | 76.0% (67.7% to 84.4%) | $0.0000 |
| B | results/sweeps/ci-test-2026-11-23:rules | 288 | 51.0% (40.6% to 61.5%) | $0.0000 |

- Paired gap, B minus A: -25.0 points (-38.5 to -10.4), cases resampled with the same draw for both sides.
- Sign test: B better on 15 cases, A better on 39, 42 tied; two-sided p = 0.001.
- Minimum detectable effect at 80% power (paired t, 96 cases): 20.5 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: A is better: B is a regression.**


## heuristic vs haiku-5.5-high, all

### B minus A over 117 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | results/sweeps/ci-test-2026-11-23:heuristic | 351 | 63.2% (54.7% to 71.8%) | $0.0000 |
| B | results/sweeps/ci-test-2026-11-23:haiku-5.5-high | 351 | 71.2% (65.2% to 76.9%) | $0.0162 |

- Paired gap, B minus A: +8.0 points (-3.7 to +19.9), cases resampled with the same draw for both sides.
- Sign test: B better on 40 cases, A better on 53, 24 tied; two-sided p = 0.213.
- Minimum detectable effect at 80% power (paired t, 117 cases): 17.5 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: no detectable difference. This design detects a gap of about 17.5 points. The observed +8.0 would need about 553 cases to be detectable.**


## heuristic vs haiku-5.5-high, not_change

### B minus A over 38 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | results/sweeps/ci-test-2026-11-23:heuristic | 114 | 0.0% (0.0% to 9.2%) | n/a |
| B | results/sweeps/ci-test-2026-11-23:haiku-5.5-high | 114 | 86.8% (77.2% to 95.6%) | $0.0160 |

- Paired gap, B minus A: +86.8 points (+77.2 to +95.6), cases resampled with the same draw for both sides.
- Sign test: B better on 35 cases, A better on 0, 3 tied; two-sided p = 0.000.
- Minimum detectable effect at 80% power (paired t, 38 cases): 13.8 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: B is better.**


## heuristic vs haiku-5.5-high, single-commit

### B minus A over 96 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | results/sweeps/ci-test-2026-11-23:heuristic | 288 | 76.0% (67.7% to 84.4%) | $0.0000 |
| B | results/sweeps/ci-test-2026-11-23:haiku-5.5-high | 288 | 66.7% (60.1% to 73.3%) | $0.0157 |

- Paired gap, B minus A: -9.4 points (-20.8 to +3.1), cases resampled with the same draw for both sides.
- Sign test: B better on 20 cases, A better on 53, 23 tied; two-sided p = 0.000.
- Minimum detectable effect at 80% power (paired t, 96 cases): 17.4 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: no detectable difference. This design detects a gap of about 17.4 points. The observed -9.4 would need about 324 cases to be detectable.**


## heuristic vs haiku-5.5-high-cite, all

### B minus A over 117 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | results/sweeps/ci-test-2026-11-23:heuristic | 351 | 63.2% (54.7% to 71.8%) | $0.0000 |
| B | results/sweeps/ci-test-2026-11-23:haiku-5.5-high-cite | 351 | 83.8% (78.9% to 88.3%) | $0.0124 |

- Paired gap, B minus A: +20.5 points (+10.3 to +31.3), cases resampled with the same draw for both sides.
- Sign test: B better on 42 cases, A better on 33, 42 tied; two-sided p = 0.356.
- Minimum detectable effect at 80% power (paired t, 117 cases): 15.4 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: no detectable difference. This design detects a gap of about 15.4 points. The observed +20.5 would need about 66 cases to be detectable.**


## heuristic vs haiku-5.5-high-cite, not_change

### B minus A over 38 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | results/sweeps/ci-test-2026-11-23:heuristic | 114 | 0.0% (0.0% to 9.2%) | n/a |
| B | results/sweeps/ci-test-2026-11-23:haiku-5.5-high-cite | 114 | 93.0% (85.1% to 99.1%) | $0.0119 |

- Paired gap, B minus A: +93.0 points (+85.1 to +99.1), cases resampled with the same draw for both sides.
- Sign test: B better on 37 cases, A better on 0, 1 tied; two-sided p = 0.000.
- Minimum detectable effect at 80% power (paired t, 38 cases): 10.3 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: B is better.**


## heuristic vs haiku-5.5-high-cite, single-commit

### B minus A over 96 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | results/sweeps/ci-test-2026-11-23:heuristic | 288 | 76.0% (67.7% to 84.4%) | $0.0000 |
| B | results/sweeps/ci-test-2026-11-23:haiku-5.5-high-cite | 288 | 82.3% (76.7% to 87.5%) | $0.0121 |

- Paired gap, B minus A: +6.2 points (-4.2 to +17.0), cases resampled with the same draw for both sides.
- Sign test: B better on 22 cases, A better on 32, 42 tied; two-sided p = 0.220.
- Minimum detectable effect at 80% power (paired t, 96 cases): 15.5 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: no detectable difference. This design detects a gap of about 15.5 points. The observed +6.2 would need about 576 cases to be detectable.**


## heuristic vs sonnet-5.5-high-cite, all

### B minus A over 117 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | results/sweeps/ci-test-2026-11-23:heuristic | 351 | 63.2% (54.7% to 71.8%) | $0.0000 |
| B | results/sweeps/ci-test-2026-11-23:sonnet-5.5-high-cite | 351 | 97.2% (94.0% to 99.4%) | $0.1289 |

- Paired gap, B minus A: +33.9 points (+25.4 to +42.7), cases resampled with the same draw for both sides.
- Sign test: B better on 41 cases, A better on 1, 75 tied; two-sided p = 0.000.
- Minimum detectable effect at 80% power (paired t, 117 cases): 12.6 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: B is better.**


## heuristic vs sonnet-5.5-high-cite, not_change

### B minus A over 38 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | results/sweeps/ci-test-2026-11-23:heuristic | 114 | 0.0% (0.0% to 9.2%) | n/a |
| B | results/sweeps/ci-test-2026-11-23:sonnet-5.5-high-cite | 114 | 93.0% (84.2% to 100.0%) | $0.1441 |

- Paired gap, B minus A: +93.0 points (+84.2 to +100.0), cases resampled with the same draw for both sides.
- Sign test: B better on 36 cases, A better on 0, 2 tied; two-sided p = 0.000.
- Minimum detectable effect at 80% power (paired t, 38 cases): 11.5 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: B is better.**


## heuristic vs sonnet-5.5-high-cite, single-commit

### B minus A over 96 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | results/sweeps/ci-test-2026-11-23:heuristic | 288 | 76.0% (67.7% to 84.4%) | $0.0000 |
| B | results/sweeps/ci-test-2026-11-23:sonnet-5.5-high-cite | 288 | 96.5% (92.7% to 99.3%) | $0.1265 |

- Paired gap, B minus A: +20.5 points (+12.5 to +29.2), cases resampled with the same draw for both sides.
- Sign test: B better on 21 cases, A better on 1, 74 tied; two-sided p = 0.000.
- Minimum detectable effect at 80% power (paired t, 96 cases): 12.0 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: B is better.**


## heuristic vs opus-5.5-high-cite, all

### B minus A over 117 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | results/sweeps/ci-test-2026-11-23:heuristic | 351 | 63.2% (54.7% to 71.8%) | $0.0000 |
| B | results/sweeps/ci-test-2026-11-23:opus-5.5-high-cite | 351 | 98.3% (95.7% to 100.0%) | $0.2038 |

- Paired gap, B minus A: +35.0 points (+26.5 to +43.6), cases resampled with the same draw for both sides.
- Sign test: B better on 41 cases, A better on 0, 76 tied; two-sided p = 0.000.
- Minimum detectable effect at 80% power (paired t, 117 cases): 12.5 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: B is better.**


## heuristic vs opus-5.5-high-cite, not_change

### B minus A over 38 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | results/sweeps/ci-test-2026-11-23:heuristic | 114 | 0.0% (0.0% to 9.2%) | n/a |
| B | results/sweeps/ci-test-2026-11-23:opus-5.5-high-cite | 114 | 94.7% (86.8% to 100.0%) | $0.2589 |

- Paired gap, B minus A: +94.7 points (+86.8 to +100.0), cases resampled with the same draw for both sides.
- Sign test: B better on 36 cases, A better on 0, 2 tied; two-sided p = 0.000.
- Minimum detectable effect at 80% power (paired t, 38 cases): 10.6 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: B is better.**


## heuristic vs opus-5.5-high-cite, single-commit

### B minus A over 96 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | results/sweeps/ci-test-2026-11-23:heuristic | 288 | 76.0% (67.7% to 84.4%) | $0.0000 |
| B | results/sweeps/ci-test-2026-11-23:opus-5.5-high-cite | 288 | 97.9% (94.8% to 100.0%) | $0.1972 |

- Paired gap, B minus A: +21.9 points (+13.5 to +30.2), cases resampled with the same draw for both sides.
- Sign test: B better on 21 cases, A better on 0, 75 tied; two-sided p = 0.000.
- Minimum detectable effect at 80% power (paired t, 96 cases): 12.0 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: B is better.**


## haiku vs haiku-cite, all

### B minus A over 117 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | results/sweeps/ci-test-2026-11-23:haiku-5.5-high | 351 | 71.2% (65.2% to 76.9%) | $0.0162 |
| B | results/sweeps/ci-test-2026-11-23:haiku-5.5-high-cite | 351 | 83.8% (78.9% to 88.3%) | $0.0124 |

- Paired gap, B minus A: +12.5 points (+6.3 to +19.1), cases resampled with the same draw for both sides.
- Sign test: B better on 42 cases, A better on 16, 59 tied; two-sided p = 0.001.
- Minimum detectable effect at 80% power (paired t, 117 cases): 9.4 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: B is better.**


## haiku vs haiku-cite, single-commit

### B minus A over 96 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | results/sweeps/ci-test-2026-11-23:haiku-5.5-high | 288 | 66.7% (60.1% to 73.3%) | $0.0157 |
| B | results/sweeps/ci-test-2026-11-23:haiku-5.5-high-cite | 288 | 82.3% (76.7% to 87.5%) | $0.0121 |

- Paired gap, B minus A: +15.6 points (+8.3 to +22.9), cases resampled with the same draw for both sides.
- Sign test: B better on 39 cases, A better on 12, 45 tied; two-sided p = 0.000.
- Minimum detectable effect at 80% power (paired t, 96 cases): 10.7 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: B is better.**


## haiku-cite vs opus-cite, all

### B minus A over 117 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | results/sweeps/ci-test-2026-11-23:haiku-5.5-high-cite | 351 | 83.8% (78.9% to 88.3%) | $0.0124 |
| B | results/sweeps/ci-test-2026-11-23:opus-5.5-high-cite | 351 | 98.3% (95.7% to 100.0%) | $0.2038 |

- Paired gap, B minus A: +14.5 points (+10.0 to +19.4), cases resampled with the same draw for both sides.
- Sign test: B better on 38 cases, A better on 2, 77 tied; two-sided p = 0.000.
- Minimum detectable effect at 80% power (paired t, 117 cases): 6.8 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: B is better.**


## haiku-cite vs opus-cite, single-commit

### B minus A over 96 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | results/sweeps/ci-test-2026-11-23:haiku-5.5-high-cite | 288 | 82.3% (76.7% to 87.5%) | $0.0121 |
| B | results/sweeps/ci-test-2026-11-23:opus-5.5-high-cite | 288 | 97.9% (94.8% to 100.0%) | $0.1972 |

- Paired gap, B minus A: +15.6 points (+10.4 to +21.2), cases resampled with the same draw for both sides.
- Sign test: B better on 34 cases, A better on 2, 60 tied; two-sided p = 0.000.
- Minimum detectable effect at 80% power (paired t, 96 cases): 7.8 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: B is better.**


## sonnet-cite vs opus-cite, all

### B minus A over 117 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | results/sweeps/ci-test-2026-11-23:sonnet-5.5-high-cite | 351 | 97.2% (94.0% to 99.4%) | $0.1289 |
| B | results/sweeps/ci-test-2026-11-23:opus-5.5-high-cite | 351 | 98.3% (95.7% to 100.0%) | $0.2038 |

- Paired gap, B minus A: +1.1 points (-0.6 to +3.4), cases resampled with the same draw for both sides.
- Sign test: B better on 2 cases, A better on 1, 114 tied; two-sided p = 1.000.
- Minimum detectable effect at 80% power (paired t, 117 cases): 3.0 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: no detectable difference. This design detects a gap of about 3.0 points. The observed +1.1 would need about 803 cases to be detectable.**


