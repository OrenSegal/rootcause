<!-- DRAFT. Not posted anywhere. Every number links to a committed file in this repository. -->

# What 2,000 graded runs taught me about evaluating CI triage agents

When a pull request's CI fails, the first question is whether the change caused it. If it did, the author fixes the code. If not, someone re-runs the job or reports a flaky test. I built a benchmark for that question and graded agents on it: 168 failed runs from 55 public Python repositories, split by repository into 51 dev cases and 117 held-out cases. The held-out sweep was six configurations, three runs per case: 2,106 graded runs ([results/sweeps/ci-test-2026-11-23](../../results/sweeps/ci-test-2026-11-23/)). Five lessons.

## 1. The obvious answer is a trap, and the data leaks

Blaming the head commit names the guilty commit in 94% of the cases the change caused. It fails every case the change did not cause. On raw accuracy over a change-heavy set, that looks good. So I report accuracy on each class and their mean (balanced accuracy). On that, the head commit scores 47%.

The second trap was in my own data. Failures the change did not cause more often have several commits under test. A rule that reads only the commit count, and never a log line, scores 66% balanced accuracy. Any agent has to beat that rule. And I read every comparison again on single-commit cases, where the count gives nothing away. If your benchmark has a feature that predicts the label without the task, find it before a model does.

## 2. Pair your comparisons, or you will call noise a result

The intervals for two configurations can overlap and still hide a clear gap, because most cases are solved by both or by neither. Only the disagreements carry information. `rootcause diff` pairs the runs by case, and reports the paired gap with a bootstrap interval, a sign test on the disagreements, and the smallest gap this many cases could detect. It says "better" only when both the interval and the test agree.

That rule cost me a headline. Haiku 5.5 with a one-line brief beat the head commit by 20.5 points, interval +10.3 to +31.3. The sign test said p = 0.36 (42 cases better, 33 worse). The verdict is "no detectable difference". The interval alone would have let me claim it.

## 3. Register the readings, then correct for how many there are

I committed the held-out config, with the grade, the brief, the rules, the escalation lint and the 21 comparisons I would read, before any model saw a test case. The first model run is eleven days after that commit in `runs.sqlite`. Then I applied a Holm correction over the 21 readings ([readings/holm.md](../../results/sweeps/ci-test-2026-11-23/readings/holm.md)). 16 survive.

The one that did not survive is the one I most wanted: the triage ladder against Opus alone.

## 4. A cheap ladder is 10.8 times cheaper, and probably a little worse

Most CI failures do not need the strongest model. The ladder sends each case to four deterministic rules first. They answer 77 of 117 held-out cases and abstain on the rest. Haiku takes what they leave. Opus runs only when one lint flags Haiku's answer: a "the change caused it" answer that cites no commit. That lint flagged 24 Haiku runs, and all 24 were wrong.

On pass rate, the ladder scores 90% at $0.019 per solved case and Opus alone scores 98% at $0.204 (balanced accuracy: 91% and 97%). The paired gap is 8.5 points, interval 3.1 to 14.2, p = 0.013, and Holm-adjusted p = 0.078. The honest summary is "probably loses 3 to 14 points for a 10.8x cost cut", not "as good for a tenth of the price". The ladder number is also a replay of logged runs, not a live run. A live comparison is now pre-registered for the first 100 labelled verdicts on real repositories.

## 5. Test the test suite

A suite that passes a good agent is not proof it can fail a bad one. I mutation-tested the agent's brief: delete an instruction, invert a rule, plant a wrong fact. The first incident suite killed 0 of 12 mutants. A second suite, built so each rule decides one scenario, killed 2 of 14, and both kills came from the one rule the grader enforces directly. A strong model often does the right thing without being told, so a prompt rule that the grader does not check is close to untested.

Then I tried to close the loop. I pre-registered a target of 5 of 10 rule mutants, designed new scenarios on dev copies, froze scored copies with new names, and ran 720 graded runs on Haiku. Dev said 4 of 10. The scored run said 1 of 10, the same as the old suite in the same run. Three dev kills vanished because the baseline itself became unstable when the names changed. A dev result on 8 scenarios told me little about the next 8 ([results/litmus/2026-12-05-loop.md](../../results/litmus/2026-12-05-loop.md)).

## What I would do again

- Split by repository, not by case. Repositories leak style.
- Report per-class accuracy and the mean. Put the trivial baselines in the same table.
- Pair every comparison. Require the interval and the test to agree.
- Commit the readings before the run. Correct for their number.
- Publish the nulls. Most of what I learned is in the readings that did not come out.

The limits are real. One person's rules proposed the labels, and the review was not blind. A blind audit of 40 cases is drawn and waiting for a second rater. 38 held-out not_change cases give per-class intervals 15 to 30 points wide. The benchmark, the harness and every result file are at https://github.com/OrenSegal/rootcause.
