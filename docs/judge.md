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

## Follow-up: wrong numbers in two other authors' answers

Read on 2026-12-30 under [judge-numbers-prereg.md](judge-numbers-prereg.md), which was committed
before any model call for it. It is exploratory: the same spent test cases, chosen after the
inconclusive result above, with answers from other authors. It is reported on its own and is
**not pooled with the 25 of 31**, which stays inconclusive.

One planted number in each Sonnet 5.5 and Opus 5.5 answer that has a number to plant: 117 plants
in 70 cases. Same judge (Sonnet 5.6), same brief, same 70% rule. The interval allows for two
answers sharing a case.

| answers by | caught | caught, net | 95% interval | by the registered rule |
|---|---|---|---|---|
| both authors | 115 of 117 | 114 of 117, 97.4% | 92.7% to 100.0% | **useful** |
| Sonnet 5.5 | 51 of 52 | 51 of 52, 98.1% | 89.9% to 100.0% | not read |
| Opus 5.5 | 64 of 65 | 63 of 65, 96.9% | 89.5% to 100.0% | not read |

- **What it settles.** On these authors' answers the judge finds a planted wrong number often
  enough to clear the bar.
- **What it does not settle.** Whether it does so on Haiku's answers, where the figure is still 25
  of 31. The rate here is higher, and this run cannot say why: the authors, the planted numbers and
  part of the cases all differ, and no comparison was registered.
- The limits above hold here too. Planted errors are not natural ones, and the string check scores
  zero on these plants by construction.
- All 234 items got a verdict on the first pass, no finding was dropped as ungrounded, and the run
  cost $3.67 at list price.

Rows and report: `results/judge/numbers-2026-12-30/`. Rows carry a key in place of the case id. The
person labelling the cards below should not open them before the sheet is scored.

## What is next

One person labels the 40 cards in `audit/judge/page.html` without seeing `draw.csv` or any verdict:

```bash
uv run python scripts/judge_sheet.py --score labels.json \
  --verdicts results/judge/test-2026-12-30/claude-sonnet-5-6.jsonl
```

Until then the judge gates nothing and no grade uses it. Rows:
`results/judge/test-2026-12-30/`; `scripts/judge_eval.py report` on that folder prints the full
table.
