# Pre-registration: wrong numbers, a follow-up to the prose judge

Status: written on 2026-12-30, before any model call for it and after the result it follows.
[judge-prereg.md](judge-prereg.md) stays as it was. Record later changes in "Deviations" at the
end, with the date and the reason.

## Why, and what kind of evidence this is

The first run caught 25 of 31 planted numbers net, 64% to 91%, which its own rule calls
inconclusive ([judge.md](judge.md)). This run asks the same question on more items: does the judge
catch a wrong number often enough?

It is **exploratory**, for three reasons. The test cases are the same spent ones. The follow-up was
chosen after seeing an inconclusive result. The answers have different authors, so a different
rate here can come from the authors and not only from the larger sample.

The result is reported on its own. It is **never pooled with the 25 of 31**, and it does not change
that verdict.

## Fixed before looking

- **Judge.** `claude-sonnet-5-6`, medium effort, no tools, through headless Claude Code.
  `judge.BRIEF` and `judge.SCHEMA` are unchanged, hash `fd0300459e8e8645`. What the judge sees and
  how a number is planted are unchanged too.
- **Answers.** From `results/sweeps/ci-test-2026-11-23/runs.sqlite`, one Sonnet 5.5 and one
  Opus 5.5 answer per test case: the first run that answered, in start order. The `anyio` cases
  are left out, as before. That gives 114 answers per author.
- **Items.** One planted number in every answer that has a number to plant. Seed 20261230, with the
  author and the case in the key. Every planted answer is also judged unbroken.
- **Count, made before any model call.** 52 Sonnet and 65 Opus answers can be planted: 117 plants
  in 70 cases, 234 items. 47 cases have both authors. The other answers hold no two-digit number
  that is in the records and can be replaced by one of the same length from another record.
- **Net catch**, as before: a finding whose quote covers the planted number and names a record the
  judge was shown, and no finding that covers the original number in the unbroken answer. An item
  with no verdict after three passes counts as missed.

## Measure and decision rule

The one measure is the net catch rate over all 117 plants.

- **Useful**: the lower bound is at least 70%.
- **Not useful**: the upper bound is below 70%.
- Anything else is inconclusive and is reported as that.

**Two answers to one case are a cluster.** They share the records and may share the difficulty, so
they are not two independent trials. The interval takes the lower of the two lower bounds and the
higher of the two upper bounds from a 95% Wilson interval on the 117 plants and a 95% bootstrap
that resamples whole cases (`cluster_bootstrap`, 10,000 draws, seed 0).

The rate per author is printed and not read against the bar.

## Can 117 plants settle it?

Probably, but not surely. If plants were independent, 92 net catches of 117 would be the fewest that
clear the bar. A simulation of this design (300 draws per cell, before any call) gives the chance of
the verdict "useful":

| true net rate | answers to one case independent | answers to one case identical |
|---|---|---|
| 75% | 20% | 14% |
| 80% | 71% | 48% |
| 85% | 99% | 88% |
| 90% | 100% | 99% |

At a true rate of 60%, "not useful" comes out 58% and 43% of the time. A true rate near 70%
stays inconclusive at this size.

## Cost

At most $10 at list price over every call, retries included. The first run paid $3.57 for 228
items, so about $3.70 is expected. The run is started with `--cap-usd 8.5`: the cap adds up all rows
already in the folder, and calls in flight can pass it. If the money runs out first, the items not
asked are counted and named as missing, and no verdict is read.

## What this cannot show

- The limits in [judge-prereg.md](judge-prereg.md) hold here: planted errors are not natural ones, a
  plant can be impossible to check from the records and still counts as missed, and the string
  check scores zero on these plants by construction.
- 26 of the 31 cases that had a planted number in the first run are among these 70, so this is not
  an independent replication.
- Judge and authors come from one vendor.

## Blind labels

The human labels of the first run are still open, on cards drawn from the same cases. Rows here
carry a key in place of the case id, and the report gives totals only. The labeller should not open
the rows before the sheet is scored.

## Commands

```bash
uv run python scripts/judge_eval.py run numbers --model claude-sonnet-5-6 --cap-usd 8.5 \
  --out results/judge/numbers-2026-12-30
uv run python scripts/judge_eval.py report-numbers results/judge/numbers-2026-12-30
```

## Deviations

None yet.
