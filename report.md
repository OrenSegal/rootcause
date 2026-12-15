### rootcause monitor: rules (ok)

| window | verdicts | answered | labelled | dropped | pending | precision (95% CI) | balanced | flagged | cost |
|---|---|---|---|---|---|---|---|---|---|
| baseline 2026-11-10..2026-12-08 | 5 | 0 | 0 | 3 | 2 | n/a | n/a | n/a | $0.00 |
| current 2026-12-08..2026-12-15 | 7 | 0 | 0 | 1 | 4 | n/a | n/a | n/a | $0.00 |

| check | status | detail |
|---|---|---|
| precision | insufficient | labelled verdicts: baseline 0, current 0; need 20 on each side |
| abstain_rate | insufficient | 7 verdicts in window |
| flag_rate | insufficient | 0 verdicts in window |
| label_backlog | ok | 2 of 4 verdicts older than 14 days have no label |
| canary | ok | 9 of 9 met their expectation on the last run |

More than one stamp in the report span: compare across the seam.

| rung: stamp | verdicts | abstain rate | labelled | precision (95% CI) |
|---|---|---|---|---|
| no model rules 1b954564670a brief - | 4 | 100% | 0 | n/a |
| no model rules 3928c32f3abb brief - | 3 | 100% | 0 | n/a |
| unstamped | 5 | 100% | 0 | n/a |
