### rootcause monitor: rules (ok)

| window | verdicts | answered | labelled | dropped | pending | precision (95% CI) | balanced | flagged | cost |
|---|---|---|---|---|---|---|---|---|---|
| baseline 2026-11-05..2026-12-03 | 6 | 0 | 0 | 3 | 3 | n/a | n/a | n/a | $0.00 |
| current 2026-12-03..2026-12-10 | 5 | 0 | 0 | 2 | 1 | n/a | n/a | n/a | $0.00 |

| check | status | detail |
|---|---|---|
| precision | insufficient | labelled verdicts: baseline 0, current 0; need 20 on each side |
| abstain_rate | insufficient | 5 verdicts in window |
| flag_rate | insufficient | 0 verdicts in window |
| label_backlog | ok | 3 of 6 verdicts older than 14 days have no label |
| canary | insufficient | one run per canary: nothing to compare |

More than one stamp in the report span: compare across the seam.

| rung: stamp | verdicts | abstain rate | labelled | precision (95% CI) |
|---|---|---|---|---|
| no model rules 1b954564670a brief - | 4 | 100% | 0 | n/a |
| unstamped | 7 | 100% | 0 | n/a |
