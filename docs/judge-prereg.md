# Pre-registration: an LLM judge for the prose of an answer

Status: written on 2026-12-30, after two runs on dev and before any judge verdict on the test
split. Record later changes in "Deviations" at the end, with the date and the reason.

## The question

`evals.grade` checks the class, the commit and the evidence ids. It never reads the summary, so
an answer can pass while its prose misstates the records it cites. Can a model, shown the summary
beside those records, find a statement the records contradict?

This is **exploratory**. The held-out CI cases were spent by the rule audit
([decisions.md](decisions.md), section 13), and the answers judged here are old recorded ones.

## Fixed before looking

- **Judge.** Primary: `claude-sonnet-5-6`. Secondary: `claude-opus-5-6`. Medium effort, no tools,
  through headless Claude Code. Brief and output schema: `judge.BRIEF` and `judge.SCHEMA`,
  first 16 hex digits of their sha256 `fd0300459e8e8645` (`tests/test_judge.py` checks it).
- **Answers.** One recorded Haiku 5.5 answer per test case, the first run that answered. The three
  `anyio` cases are left out because their answers were read while the judge was designed. That
  leaves 114 cases.
- **What the judge sees.** Every commit under test with its files, each cited log line with two
  neighbours on each side, and the last 15 error lines. Never the truth, the grade or the alert.
- **Items.** Each answer as recorded, and once with one planted error: 228 items. Seed 20261230.
  On test: 57 flips ("failed" and "passed" exchanged), 31 numbers, 26 names.
- **A plant** replaces one number or name with another from the same records, never one that
  shares a record with the original, or flips one word.
- **A catch** needs a finding whose quote covers the planted words and which names a record the
  judge was shown. A **net catch** also needs that the judge did not flag the same words in the
  unbroken answer. An item with no verdict after three passes counts as missed.

## Primary measure and decision rule

Net catch rate of the primary judge, per kind of error, with Wilson 95% intervals. The kinds are
never pooled: flips are half the items and the easiest.

- **Useful for a kind**: the lower bound is at least 70%.
- **Not useful for a kind**: the upper bound is below 70%.
- Anything else is inconclusive and is reported as that.

## The human labels

`scripts/judge_sheet.py` draws 40 cards for one blind labeller, the repository's owner: 10 recorded
answers from cases where a Haiku run failed the main grade, 20 from the other cases, 10 with a
planted error. The draw reads the main grade and no judge output, and leaves out 30 cases the same
person labels elsewhere. The page and the draw are committed before the judge runs on test. The
page says that some cards carry a planted error, not which or how many.

Reported per group, never pooled across groups: the table of person against judge, and Cohen's
kappa. The string check (numbers and names in the summary that no record contains) goes through
the same table. The judge is worth its cost only if its kappa on the recorded answers is higher
than the string check's. With 30 cards that is a direction, not a test.

## What this cannot show

- **Planted errors are not natural errors.** The catch rate says nothing about how often the
  judge finds the mistakes a model makes on its own.
- **A plant can be true or unverifiable.** The rules above remove the cases found on dev, not all.
  The 10 planted cards measure how many the labeller also calls wrong.
- **A flag on a recorded answer is not a false alarm.** It may be a real error in the answer. Only
  the human labels can tell, so until they exist the flag rate is reported with no claim.
- **The string check scores zero on planted numbers and names by construction**, because they come
  from the records. It is no baseline there and is not reported as one.
- One labeller, one author of the answers (Haiku 5.5), and one judge vendor, the same as the
  author's.

## What dev changed

Dev has 51 cases from 16 repositories. The brief was written before the first dev run and has not
changed since.

- **First run**, `results/judge/dev-2026-12-30/`: 48 of 50 plants caught. Reading the two misses
  showed that neither planted sentence was contradicted by a record, and 8 of the 20 caught names
  had been swapped inside one record, where the sentence can stay true. The planter was fixed:
  no swap inside a record, and the flipped word is drawn from every candidate.
- **Second run**, `results/judge/dev-2026-12-30-v2/`: 48 of 48 caught, 45 of 48 net (names 13 of
  16, numbers 6 of 6, flips 26 of 26). The judge flagged 10 of 51 recorded answers.

## Commands

```bash
uv run python scripts/judge_sheet.py
uv run python scripts/judge_eval.py run test --model claude-sonnet-5-6 --out results/judge/test-2026-12-30
uv run python scripts/judge_eval.py report results/judge/test-2026-12-30
```

## Deviations

None yet.
