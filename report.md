### rootcause monitor: rules (ok)

| window | verdicts | answered | labelled | dropped | pending | precision (95% CI) | balanced | flagged | cost |
|---|---|---|---|---|---|---|---|---|---|
| baseline 2026-11-18..2026-12-16 | 9 | 0 | 0 | 3 | 3 | n/a | n/a | n/a | $0.00 |
| current 2026-12-16..2026-12-23 | 10 | 0 | 0 | 7 | 2 | n/a | n/a | n/a | $0.00 |

| check | status | detail |
|---|---|---|
| precision | insufficient | labelled verdicts: baseline 0, current 0; need 20 on each side |
| abstain_rate | insufficient | 10 verdicts in window |
| flag_rate | insufficient | 0 verdicts in window |
| label_backlog | ok | 0 of 2 verdicts older than 14 days have no label |
| canary | ok | 9 of 9 met their expectation on the last run |

More than one stamp in the report span: compare across the seam.

| rung: stamp | verdicts | abstain rate | labelled | precision (95% CI) |
|---|---|---|---|---|
| no model rules 1b954564670a brief - | 4 | 100% | 0 | n/a |
| no model rules 3928c32f3abb brief - | 13 | 100% | 0 | n/a |
| unstamped | 2 | 100% | 0 | n/a |
