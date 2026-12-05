# Cross-validation readings

## Primary: qwen-base vs qwen-cv, all 168

### B minus A over 168 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | finetune/cv/results/qwen-base.jsonl | 168 | 39.3% (32.1% to 47.0%) | $0.0000 |
| B | finetune/cv/results/qwen-cv.jsonl | 168 | 62.5% (55.4% to 69.6%) | $0.0000 |

- Paired gap, B minus A: +23.2 points (+14.3 to +32.1), cases resampled with the same draw for both sides.
- Sign test: B better on 53 cases, A better on 14, 101 tied; two-sided p = 0.000.
- Minimum detectable effect at 80% power (paired t, 168 cases): 12.8 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: B is better.**

## change cases

### B minus A over 108 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | finetune/cv/results/qwen-base.jsonl | 108 | 39.8% (30.6% to 49.1%) | $0.0000 |
| B | finetune/cv/results/qwen-cv.jsonl | 108 | 81.5% (74.1% to 88.9%) | $0.0000 |

- Paired gap, B minus A: +41.7 points (+31.5 to +51.9), cases resampled with the same draw for both sides.
- Sign test: B better on 47 cases, A better on 2, 59 tied; two-sided p = 0.000.
- Minimum detectable effect at 80% power (paired t, 108 cases): 14.5 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: B is better.**

## not_change cases

### B minus A over 60 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | finetune/cv/results/qwen-base.jsonl | 60 | 38.3% (26.7% to 50.0%) | $0.0000 |
| B | finetune/cv/results/qwen-cv.jsonl | 60 | 28.3% (16.7% to 40.0%) | $0.0000 |

- Paired gap, B minus A: -10.0 points (-23.3 to +3.3), cases resampled with the same draw for both sides.
- Sign test: B better on 6 cases, A better on 12, 42 tied; two-sided p = 0.238.
- Minimum detectable effect at 80% power (paired t, 60 cases): 20.0 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: no detectable difference. This design detects a gap of about 20.0 points. The observed -10.0 would need about 232 cases to be detectable.**

## single-commit cases

### B minus A over 136 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | finetune/cv/results/qwen-base.jsonl | 136 | 39.7% (31.6% to 47.8%) | $0.0000 |
| B | finetune/cv/results/qwen-cv.jsonl | 136 | 71.3% (63.2% to 78.7%) | $0.0000 |

- Paired gap, B minus A: +31.6 points (+22.1 to +41.2), cases resampled with the same draw for both sides.
- Sign test: B better on 51 cases, A better on 8, 77 tied; two-sided p = 0.000.
- Minimum detectable effect at 80% power (paired t, 136 cases): 14.0 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: B is better.**

## test-split cases

### B minus A over 117 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | finetune/cv/results/qwen-base.jsonl | 117 | 47.0% (37.6% to 55.6%) | $0.0000 |
| B | finetune/cv/results/qwen-cv.jsonl | 117 | 64.1% (55.6% to 72.6%) | $0.0000 |

- Paired gap, B minus A: +17.1 points (+6.0 to +28.2), cases resampled with the same draw for both sides.
- Sign test: B better on 33 cases, A better on 13, 71 tied; two-sided p = 0.005.
- Minimum detectable effect at 80% power (paired t, 117 cases): 15.8 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: B is better.**

## heuristic vs qwen-cv, all

### B minus A over 168 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | finetune/cv/results/heuristic.jsonl | 168 | 60.7% (53.6% to 67.9%) | $0.0000 |
| B | finetune/cv/results/qwen-cv.jsonl | 168 | 62.5% (55.4% to 69.6%) | $0.0000 |

- Paired gap, B minus A: +1.8 points (-5.4 to +8.9), cases resampled with the same draw for both sides.
- Sign test: B better on 19 cases, A better on 16, 133 tied; two-sided p = 0.736.
- Minimum detectable effect at 80% power (paired t, 168 cases): 9.9 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: no detectable difference. This design detects a gap of about 9.9 points. The observed +1.8 would need about 5153 cases to be detectable.**

## heuristic vs qwen-cv, single-commit

### B minus A over 136 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | finetune/cv/results/heuristic.jsonl | 136 | 73.5% (66.2% to 80.9%) | $0.0000 |
| B | finetune/cv/results/qwen-cv.jsonl | 136 | 71.3% (63.2% to 78.7%) | $0.0000 |

- Paired gap, B minus A: -2.2 points (-9.6 to +5.1), cases resampled with the same draw for both sides.
- Sign test: B better on 11 cases, A better on 14, 111 tied; two-sided p = 0.690.
- Minimum detectable effect at 80% power (paired t, 136 cases): 10.4 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: no detectable difference. This design detects a gap of about 10.4 points. The observed -2.2 would need about 2981 cases to be detectable.**

## commit-count rule vs qwen-cv, all

### B minus A over 168 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | finetune/cv/results/commit-count.jsonl | 168 | 73.8% (67.3% to 80.4%) | n/a |
| B | finetune/cv/results/qwen-cv.jsonl | 168 | 62.5% (55.4% to 69.6%) | $0.0000 |

- Paired gap, B minus A: -11.3 points (-19.0 to -3.6), cases resampled with the same draw for both sides.
- Sign test: B better on 13 cases, A better on 32, 123 tied; two-sided p = 0.007.
- Minimum detectable effect at 80% power (paired t, 168 cases): 11.0 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: A is better: B is a regression.**

## commit-count rule vs qwen-cv, single-commit

### B minus A over 136 cases

| side | results | scored runs | pass rate (95% CI, cases resampled) | cost per solved |
|---|---|---|---|---|
| A | finetune/cv/results/commit-count.jsonl | 136 | 73.5% (66.2% to 80.9%) | n/a |
| B | finetune/cv/results/qwen-cv.jsonl | 136 | 71.3% (63.2% to 78.7%) | $0.0000 |

- Paired gap, B minus A: -2.2 points (-9.6 to +5.1), cases resampled with the same draw for both sides.
- Sign test: B better on 11 cases, A better on 14, 111 tied; two-sided p = 0.690.
- Minimum detectable effect at 80% power (paired t, 136 cases): 10.4 points.
- Cost per solved counts spend on failed runs and harness errors.

**Verdict: no detectable difference. This design detects a gap of about 10.4 points. The observed -2.2 would need about 2981 cases to be detectable.**

## Secondary readings, Holm-corrected

| reading | B better | A better | p | Holm p |
|---|---|---|---|---|
| change cases | 47 | 2 | 4.4e-12 | 3.5e-11 |
| not_change cases | 6 | 12 | 0.24 | 0.95 |
| single-commit cases | 51 | 8 | 9.1e-09 | 6.3e-08 |
| test-split cases | 33 | 13 | 0.0045 | 0.027 |
| heuristic vs qwen-cv, all | 19 | 16 | 0.74 | 1 |
| heuristic vs qwen-cv, single-commit | 11 | 14 | 0.69 | 1 |
| commit-count rule vs qwen-cv, all | 13 | 32 | 0.0066 | 0.033 |
| commit-count rule vs qwen-cv, single-commit | 11 | 14 | 0.69 | 1 |

## Balanced accuracy (the registered primary metric)

Paired gap B minus A, 95% interval from 10,000 draws that resample cases within each class.

| A | B | cases | A | B | gap, B minus A |
|---|---|---|---|---|---|
| qwen-base | qwen-cv | all (168) | 39.1% | 54.9% | +15.8 (+7.2 to +24.3) |
| qwen-base | qwen-cv | single-commit (136) | 37.7% | 58.3% | +20.6 (+9.8 to +31.2) |
| heuristic | qwen-cv | all (168) | 47.2% | 54.9% | +7.7 (+1.0 to +14.6) |
| heuristic | qwen-cv | single-commit (136) | 50.0% | 58.3% | +8.3 (-0.1 to +16.6) |
| commit-count | qwen-cv | all (168) | 66.3% | 54.9% | -11.4 (-20.8 to -1.9) |
| commit-count | qwen-cv | single-commit (136) | 50.0% | 58.3% | +8.3 (-0.1 to +16.6) |

## Answers

| config | answered | no answer | said change | said not_change |
|---|---|---|---|---|
| qwen-base | 149 | 19 | 75 | 74 |
| qwen-cv | 165 | 3 | 133 | 32 |

## Training

| fold | rows | seconds | final train loss |
|---|---|---|---|
| 0 | 134 | 7424 | 0.04410798498429358 |
| 1 | 134 | 4576 | 0.048794323030640095 |
| 2 | 134 | 4815 | 0.057422200217843056 |
| 3 | 135 | 4543 | 0.052188935963546526 |
| 4 | 135 | 3873 | 0.04179068501381313 |
