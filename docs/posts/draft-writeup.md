<!-- DRAFT. Not posted anywhere. Every number comes from a committed file in this repository. One gap is open: the human labels in lesson 6. -->

# What 2,000 graded runs taught me about evaluating CI triage agents

When a pull request's CI fails, the first question is whether the change caused it. If it did, the author fixes the code. If not, someone re-runs the job or reports a flaky test. I built a benchmark for that question and graded agents on it: 168 failed runs from 55 public Python repositories, split by repository into 51 dev cases and 117 held-out cases. The held-out sweep was six configurations, three runs per case: 2,106 graded runs ([results/sweeps/ci-test-2026-11-23](../../results/sweeps/ci-test-2026-11-23/)). My own rules proposed most of the labels and my review was not blind, so keep that in mind for every number here. Six lessons.

## 1. The obvious answer is a trap, and the data leaks

Blaming the head commit names the guilty commit in 94% of the cases the change caused. It fails every case the change did not cause. On raw accuracy over a change-heavy set, that looks good. So I report accuracy on each class and their mean (balanced accuracy). On that, the head commit scores 47%.

The second trap was in my own data. Failures the change did not cause more often have several commits under test. A rule that reads only the commit count, and never a log line, scores 66% balanced accuracy. Any agent has to beat that rule. And I read every comparison again on single-commit cases, where the count gives nothing away. There, Opus 5.5 and Sonnet 5.5 still beat the head commit by about 21 points. Haiku 5.5 does not, as far as this many cases can show.

## 2. Pair your comparisons, or you will call noise a result

The intervals for two configurations can overlap and still hide a clear gap. A case that both solve, or both fail, says nothing about which is better. Only the disagreements do. `rootcause diff` pairs the runs by case, and reports the paired gap with a bootstrap interval, a sign test on the disagreements, and the smallest gap this many cases could detect. It says "better" only when both the interval and the test agree.

That rule cost me a headline. Haiku 5.5 with one extra line in its brief beat the head commit by 20.5 points of pass rate, interval +10.3 to +31.3. The sign test counts cases, not points: 42 better, 33 worse, p = 0.36. Haiku won by a lot where it won, and lost by less where it lost. The verdict is "no detectable difference".

## 3. Register the readings, then correct for how many there are

I committed the held-out config, with the grade, the brief, the rules, the escalation lint and the 21 comparisons I would read, before any model saw a test case. The first model run is eleven days after that commit in `runs.sqlite`. Then I applied a Holm correction over the 21 readings ([readings/holm.md](../../results/sweeps/ci-test-2026-11-23/readings/holm.md)). 15 survive.

One of the six that did not is the one I most wanted: the triage ladder against Opus alone.

## 4. A cheap ladder saves money, and probably loses a little

The idea was to save the strongest model for the cases that need it. The ladder I registered sends each case to four deterministic rules first. They answer 77 of 117 held-out cases and abstain on the rest. Haiku takes what they leave. Opus runs only when one lint flags Haiku's answer: a "the change caused it" answer that cites no commit. That lint flagged 24 Haiku runs, and all 24 were wrong.

On pass rate, the ladder scores 90% at $0.019 per solved case and Opus alone scores 98% at $0.204 (balanced accuracy: 91% and 97%). The paired gap is 8.5 points, interval 3.1 to 14.2, p = 0.013, and Holm-adjusted p = 0.078. The honest summary is "probably loses 3 to 14 points for a 10.8x cost cut", not "as good for a tenth of the price". The ladder number is also a replay of logged runs, not a live run.

Then I audited the rules case by case. To keep answering, a rule had to be right at least 95% of the time by the lower end of its interval. None met that, so the code now holds all four back and Haiku answers first. Replayed on the same cases, that ladder scores 94.9% balanced accuracy at $0.034 per solved case, against 97.4% at $0.204 for Opus alone. That is about 6 times cheaper, not 10.8. It is exploratory, because the audit read the held-out cases ([docs/rule-audit.md](../rule-audit.md)).

## 5. Test the test suite

A suite that passes a good agent is not proof it can fail a bad one. I mutation-tested the agent's brief: delete an instruction, invert a rule, plant a wrong fact. The first incident suite killed 0 of 12 mutants. A second suite, built so each rule decides one scenario, killed 2 of 14, and both kills came from the one rule the grader enforces directly. A strong model often does the right thing without being told, so a prompt rule that the grader does not check is close to untested.

Then I tried to close the loop. I pre-registered a target of 5 of 10 rule mutants, designed new scenarios on dev copies, froze scored copies with new names, and ran 720 runs on Haiku. 48 of them were errors, all from an empty brief that the API rejects. Dev said 4 of 10. The scored run said 1 of 10, the same as the old suite in the same run. Three dev kills vanished because the baseline itself became unstable when the names changed. A dev result on 8 scenarios told me little about the next 8 ([results/litmus/2026-12-05-loop.md](../../results/litmus/2026-12-05-loop.md)).

## 6. A grade can pass an answer whose text is wrong

My grade checks the class, the commit and the evidence ids. It never reads the summary, so an answer can pass while its text misstates the log lines it cites. I tried a model as a judge for that. It reads the summary next to the cited records and lists the statements the records contradict.

To score a judge, I need errors I already know. So I took one recorded Haiku 5.5 answer for each of 114 held-out cases and planted one error in a copy of each. I swapped "failed" and "passed", or replaced a name or a number with another one from the same records. The judge read both versions. A catch counted only if it covered the planted words and the judge had not flagged the same words in the original. Before the run I set the bar: the lower end of the 95% interval must be at least 70%.

| planted error | Sonnet 5.6 as judge | by my rule |
|---|---|---|
| "failed" and "passed" swapped | 50 of 57 (77% to 94%) | useful |
| a wrong name | 23 of 26 (71% to 96%) | useful, narrowly |
| a wrong number | 25 of 31 (64% to 91%) | inconclusive |

Numbers did not settle, so I registered a second run on numbers only, in answers written by Sonnet 5.5 and Opus 5.5. The judge caught 114 of 117. The interval is 92.7% to 100.0%. It is the wider of two methods, because some cases appear twice, once per author. That clears the bar for those answers. I do not add it to the 25 of 31. I chose it after seeing an inconclusive result, and the answers have other authors, so the Haiku figure stays inconclusive ([docs/judge.md](../judge.md)).

What this does not show:

- **Planted errors are not natural ones.** The mistakes a model makes on its own may be harder to see. I have no catch rate for those.
- **A simple string check is not a fair rival here.** It looks for names and numbers that no record contains. My planted ones come from the records, so it scores zero on them by construction.
- **My first plants were flawed.** On the dev cases the judge caught 48 of 50. When I read the two misses, no record contradicted the planted sentence. 8 of the 20 names it caught had been swapped inside one record, where the sentence can stay true. I fixed the planting before the held-out run. Some plants that cannot be checked still got through, and they count as misses.
- **The held-out cases were already spent.** The rule audit had read them. Both judge runs are exploratory.

The judge also flags some answers as they were recorded. I do not know yet whether it is right when it does.

> **[GAP: HUMAN LABELS. NOT DONE YET.]** I am labelling 40 cards without seeing which carry a planted error or what the judge said. Add here: how often the judge and I agree, for each group of cards, and the same for the string check. Until then this post claims nothing about the judge's flags on real answers, and the judge gates nothing.

## What I would do again

- Split by repository, not by case.
- Report per-class accuracy and the mean. Put the trivial baselines in the same table.
- Pair every comparison. Require the interval and the test to agree.
- Commit the readings before the run. Correct for their number.
- Test a judge on errors you planted, and read its misses. Mine showed that my plants were wrong.
- Publish the nulls. Most of what I learned is in the readings that did not come out.

The limits are real. My rules proposed most of the labels, and one of the four triage rules used the same error patterns, so there it partly agreed with itself. A blind audit of 40 case labels is drawn and waiting for a second rater. It is separate from the 40 judge cards. 38 held-out not_change cases give per-class intervals 15 to 30 points wide. The benchmark, the harness and every result file are at https://github.com/OrenSegal/rootcause.
