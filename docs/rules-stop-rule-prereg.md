# Pre-registration: the free rules obey the audit's stop rule

Status: written on 2026-12-09, before any code change and before any replay of the changed
rules. Record later changes in "Deviations" at the end, with the date and the reason.

## The change

Each triage rule (`environment`, `docs_only`, `one_commit_named`, `matrix_minority`) gets an
explicit state, `answers` or `abstains`, in one table in `application/triage.py`. The rules
engine reads that table and nothing else to decide whether a rule's verdict is an answer.

- First match still wins. If the first rule that fires is set to abstain, the engine
  abstains. It does not fall through to a later rule, because the audit measured each rule
  only on the cases where it was the first to fire.
- An abstaining rule keeps its code and its evidence. The engine records its finding in the
  run's note, so a person, the live ledger and a later audit can see what it would have said.
  The finding is not added to the model rung's prompt: the committed Haiku and Opus runs were
  made without it, and a prompt change cannot be checked without spending.
- The ladder itself does not change: rules, then Haiku, then Opus on the
  `change_without_commit` lint or a missing answer.

## Decision rule

The states are set from the stop rule in `docs/rule-audit.md`, as computed in
`docs/rule-audit-tables.md`: a rule answers only if its Wilson lower bound is at least 95% on
dev and on test. No rule passes, so all four are set to abstain.

A later session may set a rule back to `answers` only from data the audit did not read: live
breaks labelled by `adapters/github_actions.label`, with the same 95% Wilson lower bound on the
cases where that rule fired first. The engine's note records the rule that fired, so the live
ledger collects that evidence while the rule abstains.

## What is exploratory

The 117 held-out cases are spent for rule design: the audit read them rule by rule before
this change. Every number computed on them after this change is exploratory, and the
write-up says so. That includes the replay below.

## Expected reading, written before the replay

Replaying `results/sweeps/ci-test-2026-11-23` with every rule abstaining should reproduce the
audit's "rules abstain unless they pass the stop rule" arm: balanced accuracy 94.9%, -2.5
points against Opus alone (repository bootstrap -5.2 to +0.1), $0.0344 per solved case. The
lint that decides escalation, `change_without_commit`, does not read the rules' answer, so
removing the rules' answers should not change which Haiku runs escalate. Any difference from
these figures is reported with its cause.

With every rule set to answer, the engine must reproduce the published `rules` rows on all
117 test cases and the published ladder (`readings/ladder.jsonl`) on all 351 runs.

## Not changed here

The README headline figures for the ladder, the committed rows under `results/` and
`benchmarks/`, and `docs/monitor-live-prereg.md` apart from a dated Deviations entry.

## Deviations

- **D1, 2026-12-09, before any live label with a class.** How live evidence sets a state is now written in code (`application/loop.py`, `docs/loop.md`), and it adds three things this registration did not state. (1) Demotion: a rule set to answer is set back to abstain when its live Wilson lower bound falls below 95%. (2) The `environment` rule does not count live labels the miner gave from its environment-error pattern, because that pattern is a copy of the rule's; re-run and fix labels count. (3) The evidence is the cases where the rule fired first, held or answering, in dev-side repositories only, and only breaks that failed before the month of the newest frozen live set. A proposed change is then judged once on that set's test part. No live label with a class existed when this was written.
