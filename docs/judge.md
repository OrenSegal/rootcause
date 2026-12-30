# An LLM judge for the prose of an answer: results

Read on 2026-12-30 under [judge-prereg.md](judge-prereg.md), which was committed before the run.
Exploratory: the held-out cases were spent earlier. **The human labels do not exist yet**, so this
page says how often the judge finds an error that was planted, and nothing about how often it is
right when it flags a real answer.

`evals.grade` never reads an answer's summary. The judge reads it beside the cited records and
lists statements those records contradict. 114 recorded Haiku 5.5 answers, each as recorded and
once with one planted error.

## Result

Net catches: the finding covers the planted words, and the judge did not flag the same words in
the unbroken answer. The bar, set in advance, is a lower bound of at least 70%.

| planted error | Sonnet 5.6 (primary) | by the registered rule | Opus 5.6 (secondary) |
|---|---|---|---|
| "failed" and "passed" exchanged | 50 of 57, 88% (77% to 94%) | useful | 54 of 57, 95% (86% to 98%) |
| a name from another record | 23 of 26, 88% (71% to 96%) | useful, narrowly | 23 of 26, 88% (71% to 96%) |
| a number from another record | 25 of 31, 81% (64% to 91%) | inconclusive | 25 of 31, 81% (64% to 91%) |

- One more missed name would have made names inconclusive.
- Dev was higher (45 of 48 net). The test figures are the ones to quote.
- Opus costs about twice as much ($6.54 against $3.57 at list price for 228 items) and differs
  only on flips. No comparison between the two was registered.
- Every item got a verdict, and no finding quoted words that were not in the summary.

## Flags on answers as recorded

Sonnet flags 22 of 114 (19%), Opus 20 of 114, and they agree on whether to flag 108. A flag may be
a real mistake in the answer or a false alarm; two models from one vendor agreeing does not settle
which. The string check, which looks for numbers and names no record contains, flags 56 of 114.

## Why some plants were missed

Post hoc, and it changes no number above. Five of Sonnet's twelve misses are on no blind sheet and
were read by the model that wrote this page. At least one cannot be caught from the records:
"about 16 minutes before the run" became 30, and no record shown gives a time. Such a plant counts
as missed all the same.

## What is next

One person labels the 40 cards in `audit/judge/page.html` without seeing `draw.csv` or any verdict:

```bash
uv run python scripts/judge_sheet.py --score labels.json \
  --verdicts results/judge/test-2026-12-30/claude-sonnet-5-6.jsonl
```

Until then the judge gates nothing and no grade uses it. Rows:
`results/judge/test-2026-12-30/`; `scripts/judge_eval.py report` on that folder prints the full
table.
