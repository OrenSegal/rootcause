# Pre-registration: a blind audit of the CI benchmark labels

Status: registered on 2026-12-05, with the draw, before anyone labels a case. Do not change this file, `audit/sheet.html` or `audit/blank.csv` after the first audit row is filled. Record each deviation at the end, with the date and the reason.

## Question

The benchmark labels came from one person's rules and one person's review. No agreement figure exists. Does a second person, who reads the same evidence without the label, give the same class?

## Data

- **The draw.** 40 of the 168 cases in `benchmarks/ci/labels.csv`: 10 from each stratum of class (change, not_change) and split (dev, test). `scripts/audit_sheet.py` draws them with seed 20261205, then shuffles the order. The 40 ids are in `audit/blank.csv`.
- **What the auditor sees.** `audit/sheet.html`: the failed job and step, the commits under test with their files, what the next green run changed (fix commits and files, or "the same commit again"), and the end of the failing step's log. A link to the run on GitHub is allowed.
- **What the auditor does not see.** The label, the class, the category, the guilty commit, the label source, the mining round, the verdict notes and every result file. A test (`tests/test_audit.py`) checks that a card does not change when these fields change.
- **The auditor.** One person who did not write the labelling rules. The author of the benchmark must not fill the sheet. Claude must not fill it.

## Metric and decision rule

- **Primary.** Cohen's kappa between the auditor's class and the benchmark class, over the 40 cases. "unsure" stays a separate category, so it counts against agreement. The interval is a 95% bootstrap over cases (10,000 draws, seed 0).
- **Decision.**
  - Kappa at least 0.8: the labels are reliable for the claims made so far.
  - Kappa from 0.6 to below 0.8: moderate. Report the kappa next to every class-level claim.
  - Kappa below 0.6: the benchmark labels need a second review before any new claim.
- **Also report.** Kappa without the "unsure" cases, with its n. Raw agreement. Commit agreement on the cases that both call change. Every disagreement, in a table. The median minutes per case.

## Known limit, written before the audit

The auditor reads the same evidence that the labelling rules read: the fix's files and whether a re-run passed. Agreement shows that a person who reads that evidence reaches the same class. It does not show that the evidence is right. For example, a re-run that passed is strong evidence of a flaky failure, and the sheet shows it.

## Deviations

None yet.
