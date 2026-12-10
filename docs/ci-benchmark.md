# Did the change break the build?

When a pull request's CI run fails, the first question is whether the change under test caused it. If it did, the author fixes the code. If it did not, someone re-runs the job, pins a dependency or reports a flaky test. Getting this wrong in either direction wastes time: a developer chases a failure their change did not cause, or a real break gets re-run until it passes by luck.

This write-up describes a benchmark of real CI failures that asks that question, what it takes to grade it honestly, and how a cheap triage pipeline compares with the strongest model on its own.

## The benchmark

168 failed GitHub Actions runs on pull requests from 55 public Python repositories. Each case is one failed run with its job tree, the failed jobs' log lines and the commits under test with the files each changed. The truth is one of two classes:

- **change**: a commit under test caused the failure. The truth names that commit. 108 cases.
- **not_change**: something else did, such as a flaky test, a network error, a runner fault or an upstream release. 60 cases.

Cases come from two mining passes. The first took red-to-green pairs on pull-request branches and proposed a label from what the fix touched. The second took runs whose first attempt failed and whose re-run of the same commit passed. Every kept case was reviewed against its failed log. The data card in [`benchmarks/ci/README.md`](../benchmarks/ci/README.md) lists every drop and exclusion with its reason.

The split is by repository. Dev has 51 cases from 16 repositories. The held-out test set has 117 cases from 39 other repositories. Everything below that was tuned, was tuned on dev.

## Grading

An answer passes when it gets the class right and, for a change case, cites the guilty commit. A not_change answer passes without a commit. The report gives accuracy on each class and their mean (balanced accuracy), because the classes are unequal and a one-sided answer can score well on raw accuracy.

Two baselines show why. Blaming the head commit names the guilty commit in 94% of change cases and fails every not_change case. The second baseline uses a leak in the data: not_change cases more often have several commits under test. Answering "not caused by the change" whenever there is more than one commit, and blaming the head commit otherwise, gets 75% raw accuracy (66% balanced) on test without reading a log (`scripts/ci_baselines.py`). A model has to beat that, and every comparison is also read on single-commit cases, where the leak gives nothing.

## Comparing two configurations

`rootcause diff A B` answers one question: did B beat A, or is the gap noise? It pairs the two result sets by case, so each case is compared with itself, and reports the paired gap with a resampled interval, a sign test on the cases where the two disagree, and the minimum detectable effect at this sample size. With `--fail-on-regression` it exits non-zero when A is better, so it can gate a pull request that changes a prompt or a model.

Pairing matters at this size. Two configurations can each have a wide interval while their paired gap is clear, because most cases are solved by both or neither and only the disagreements carry information.

## A triage ladder

Most CI failures do not need the strongest model. The ladder sends each case down three rungs:

1. **Rules.** Four deterministic rules, meant to answer only when they are sure: every failed job shows a known environment error; every commit changes only documentation; the failing lines name files exactly one commit changed; or a minority of one matrix failed and the failing lines name no changed file. Otherwise they abstain. They cost nothing.
2. **A cheap model** answers what the rules leave.
3. **A strong model** answers only when a lint flags the cheap answer as likely wrong.

The lints are free checks on an answer: a change answer that cites no commit; a blamed commit that changed no file the failing lines name; no log query that could return a failed job's lines; low stated confidence; a not_change answer while one step fails in every job of a matrix; and disagreement with a rule that answered. Each lint was scored on dev by how often it caught a wrong answer. Only one was kept for escalation: a change answer that cites no commit.

Since 2026-12-09 every rule is set to abstain, because none passed the audit's stop rule ([rule-audit.md](rule-audit.md)), so the code's ladder starts at the cheap model. This page reports the pre-registered ladder, every rule answering, which `rootcause ladder --all-rules-answer` reproduces. The ladder as the code runs it scores 94.9% balanced accuracy at $0.0344 per solved case, an exploratory reading ([rule-audit.md](rule-audit.md#reading-after-the-stop-rule-2026-12-09-exploratory)).

`rootcause ladder` replays the ladder from a finished sweep. It calls no model: repeat i of the cheap model pairs with repeat i of the strong model, an escalated case costs both runs, and the output feeds straight into `rootcause diff`.

## What was registered before the held-out run

The held-out sweep config, [`sweeps/ci-test.yaml`](../sweeps/ci-test.yaml), was committed before any model ran on the test cases. It fixes the grade, the brief, the rules, the escalating lint and the comparisons to read:

1. each model against the head-commit baseline, overall and on not_change;
2. Haiku with and without the brief line that asks for the guilty commit's id;
3. Haiku against Opus, both with that line;
4. the ladder against Opus alone.

Each is also read on single-commit cases. Six configurations, three repeats, 117 cases: 2,106 runs.

## Results

All numbers are from `results/sweeps/ci-test-2026-11-23/`: 117 held-out cases, 3 runs per case, 2,106 runs, 0 harness errors. The model runs cost $121.96 in total. Each reading below is the `rootcause diff` verdict, as `results/sweeps/ci-test-2026-11-23/readings/diffs.md` records it. The verdict says "better" only when the paired interval excludes zero and the sign test is significant. When the two disagree, the verdict is "no detectable difference".

```mermaid
flowchart LR
  R["rules<br/>answer 77 of 117"] -->|abstain| H["Haiku 5.5, cite line"]
  R -->|answer| A1(["answer"])
  H -->|no lint| A2(["answer"])
  H -->|change answer<br/>with no commit| O["Opus 5.5, cite line"]
  O --> A3(["answer"])
```

| configuration | change | not_change | balanced | cost per run |
|---|---|---|---|---|
| head commit | 94% | 0% | 47% | $0 |
| commit-count rule | 92% | 39% | 66% | $0 |
| rules (answered cases only: 77 of 117) | 79% | 97% | 88% | $0 |
| Haiku 5.5 | 64% | 87% | 75% | $0.0116 |
| Haiku 5.5, cite line | 79% | 93% | 86% | $0.0104 |
| Sonnet 5.5, cite line | 99% | 93% | 96% | $0.1252 |
| Opus 5.5, cite line | 100% | 95% | 97% | $0.2003 |
| ladder | 87% | 96% | 91% | $0.0170 |

**1. Each model against the head commit.** The head commit fails every not_change case, so every model is better on not_change (+74 to +95 points, p < 0.001). Overall and on single-commit cases, the result changes with the model:

- Sonnet and Opus with the cite line are better overall (+33.9 and +35.0 points) and on single-commit cases (+20.5 and +21.9 points). On single-commit cases the head commit wins on 1 case against Sonnet and on 0 against Opus.
- Haiku with the cite line has a gap of +20.5 points overall (interval +10.3 to +31.3). The sign test does not agree (42 cases better, 33 worse, p = 0.36), so the verdict is no detectable difference. On single-commit cases the gap is +6.2 points (interval -4.2 to +17.0): no detectable difference.
- Haiku without the cite line has no detectable difference overall (+8.0) and on single-commit cases (-9.4). On single-commit cases the head commit is better on 53 cases and Haiku on 20.
- The rules, read on all 117 cases with abstentions as failures, are worse than the head commit on single-commit cases (-25.0 points, p = 0.001). The rules are not made to answer alone. They are the first rung of the ladder.

The cause: on a single-commit change case, the head commit is the guilty commit, so the head-commit answer is correct by construction. A model beats it there only when it also gets the not_change cases right without losing change cases. Haiku loses too many change cases.

**2. The cite line on unseen repositories.** The brief line that asks for the guilty commit's id was chosen on dev. On test it holds: Haiku with the line is better by +12.5 points (+6.3 to +19.1; 42 cases better, 16 worse; p = 0.001). On single-commit cases it is better by +15.6 points. The gain is on change cases (64% to 79%), where an answer with no commit fails.

**3. Haiku against Opus, both with the cite line.** Opus is better by +14.5 points (+10.0 to +19.4; 38 cases better, 2 worse; p < 0.001), and by +15.6 points on single-commit cases. Opus costs 19 times as much per run.

**4. The ladder against Opus alone.** Opus alone is better by 8.5 points (interval 3.1 to 14.2; 12 cases better, 2 worse; p = 0.013). This reading does not survive the correction for 21 readings (Holm p = 0.078). Read it as a probable loss of 3 to 14 points, not as a confirmed one. The ladder costs $0.0189 per solved case and Opus costs $0.2038: the ladder is 10.8 times cheaper per solved case. On single-commit cases the gap is -7.3 points with no detectable difference (p = 0.065); this design detects a gap of about 8.7 points there.

- Rules coverage on test: 77 cases answered of 117 (231 of 351 runs); 198 of the 231 answered runs are correct (86%). A not_change answer from the rules was correct in 84 of 87 runs.
- Ladder escalations: 24 of 120 cheap answers. The escalating lint (change answer with no commit) flagged 24 Haiku runs on cases where the rules abstained, and all 24 were wrong (precision 100%, recall 96% on those cases).
- Not registered, read for information only: Sonnet against Opus, both with the cite line, has no detectable difference (+1.1 points for Opus; 2 cases better, 1 worse). Sonnet costs 0.63 times as much per solved case.
- Test cases every model gets wrong (at most 1 of 3 runs correct for each model): `ci-scikit-learn-44703893474` and `ci-yarl-40324913764`. Both are single-commit not_change cases. The rules get `ci-yarl-40324913764` right in 3 of 3 runs. These cases are listed for review. They are not relabelled.

### Provenance and multiple readings

- **Registration.** `sweeps/ci-test.yaml` was committed in b9ce6bc on 2026-11-23. The first model run started on 2026-12-04 at 23:45 UTC (`runs.sqlite`, table `runs`). Between the two commits, `labels.csv` changed only in the licence column, and two notes in `verdicts.csv` were made more accurate. No truth, split, rule, lint or brief changed.
- **Multiple readings.** The registration has 21 readings. `readings/holm.py` recomputes each exact sign-test p-value and applies the Holm correction to the family. `readings/holm.md` gives the table. 16 readings survive. The ladder against Opus alone (p = 0.013, Holm p = 0.078) does not survive.
- **When the two tests disagree.** `rootcause diff` says "better" only when the resampled interval excludes zero and the sign test is significant. On single-commit cases, the head commit is better than Haiku without the cite line on 53 cases and worse on 20 (Holm p = 0.0014). The interval (-20.8 to +3.1 points) includes zero, so the verdict stays "no detectable difference".

### What this does not show

- The ladder result is a replay, not a live run. Repeat i of Haiku pairs with repeat i of Opus.
- The rules and the lint were tuned on dev. These are their first numbers on unseen repositories.
- 38 not_change cases give per-class intervals of 15 to 30 points. A gap on not_change smaller than about 20 points cannot be detected.

## Limits

- **Labels were reviewed, not blind.** The same author's rules proposed every rule label, and the review judged the proposed label. The planned blind audit with an agreement figure was not run.
- **One person's rules proposed the labels.** Their blind spots are the benchmark's blind spots.
- **not_change is mostly one kind.** 37 of 60 not_change cases are re-run-passed failures: flaky tests, network and download errors, runner faults. Upstream releases and base-branch breaks are a handful of cases.
- **The commit count leaks the class.** not_change cases more often have several commits under test. Each comparison is also read on single-commit cases for this reason.
- **One rule's precision is inflated by how cases were mined.** The `environment` rule uses the same error patterns the miner used to propose not_change labels, so on rule-labelled cases it partly agrees with itself.
- **The rules and the escalating lint were tuned on dev.** The test split was not used to choose or change them, but they were chosen by looking at dev answers, so dev numbers for them are optimistic and are not reported as results.
- **Small n.** 38 not_change cases in test give a per-class interval about 30 points wide.
