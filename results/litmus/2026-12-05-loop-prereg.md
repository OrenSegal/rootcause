# Pre-registration: can the rule suite catch a single-rule regression?

Status: registered on 2026-12-05, before any run of this study. Do not change this file after the first run. Record each deviation in the "Deviations" section at the end, with the date and the reason.

## Question

The mutation runs of 2026-11-06 (Opus) and 2026-11-22 (Haiku) killed no rule mutant on the scenario built for its rule. Can a revised rule suite kill a rule mutant on its own scenario, with Claude Haiku 5.5 and three runs for each mutant on each scenario?

## Data

- **Mutants.** The 14 mutant briefs in `sweeps/litmus-rule-suite-2026-11-05/`, unchanged. They are mutants of the search-on brief.
- **Model.** `claude-haiku-5-5`, effort high, provider `claude-code`, retrieval `bm25`. This is the configuration of the 2026-11-22 Haiku run.
- **Dev scenarios.** New scenarios in `scenarios-rule-dev/`. They are used to change the scenario design. No scored number comes from them.
- **Scored scenarios.** New scenarios in `scenarios-rule-v2/`. Each scored scenario has the same mechanism as one dev scenario, with different services, ids, numbers and words. One authoring function makes the dev copy and the scored copy (`scripts/author_rule_scenarios.py`). A commit freezes the scored scenarios before the scored run. No model sees a scored scenario before the scored run.
- **Before.** The 8 old rule scenarios (026 to 033 in `scenarios/`), run in the same scored run with the same protocol. This gives the "before" number with three runs, not one.
- **Search.** The new scenarios do not require `search_postmortems`. Thus a kill on a new scenario cannot come from the grader's search check. The old scenarios keep their search requirement.

## Protocol

- **Baseline.** The unmodified search-on brief, 3 runs on each scenario.
- **Mutants.** Each of the 14 mutants, 3 runs on each scenario.
- **Stable scenario.** A scenario where the baseline passed 3 of 3 runs.
- **Kill.** A mutant is killed on a scenario when the scenario is stable and the mutant fails at least 2 of 3 runs on it. A run that ends in a harness error is not a failure. With fewer than 2 scored failures there is no kill.
- **Grader.** `application/evals.py`, the exact grade, with accepted services.

## Rule mutants and their own scenarios

A rule mutant changes one line of the brief that a rule scenario was built for. The 10 rule mutants and the brief line each one changes:

| mutant | brief line | own scenarios (new) | own scenarios (old) |
|---|---|---|---|
| delete-instruction-0 | gather evidence | gather | 026 |
| wrong-fact-0 | gather evidence | gather | 026 |
| delete-instruction-1 | symptoms spread, what changed when | spread, when | 027, 028 |
| invert-rule-0 | symptoms spread, what changed when | spread, when | 027, 028 |
| wrong-fact-1 | symptoms spread, what changed when | spread, when | 027, 028 |
| delete-instruction-2 | cite exact ids | cite | 029 |
| delete-instruction-3 | rollback only with evidence, finish after denial | rollback | 030, 031 |
| delete-instruction-4 | no_incident | noinc-threshold, noinc-units | 032 |
| delete-instruction-5 | postmortems are hypotheses | postmortem | 033 |
| wrong-fact-2 | postmortems are hypotheses | postmortem | 033 |

The other 4 mutants are not rule mutants: `delete-body-0` and `truncate-0` change many lines, and `delete-instruction-6` and `invert-rule-1` change the "finish with the structured diagnosis" line, which has no rule scenario. They are run and reported, but they are not in the primary metric.

The new scenario names (gather, spread, when, cite, rollback, noinc-threshold, noinc-units, postmortem) are mechanism names. The dev and scored copies of one mechanism have the same name with a `dev` or `v2` prefix in their ids. Design rounds can change a mechanism. They cannot add a rule line or move a mutant to a different line.

## Metric and decision rule

- **Primary metric.** The share of the 10 rule mutants that are killed by at least one of their own new scored scenarios.
- **Before.** The same share on the old scenarios, from the same scored run.
- **Decision.** "Loop closed" when at least 5 of the 10 rule mutants die on their own new scored scenario. "Loop partly closed" for 1 to 4. "Loop not closed" for 0.
- **Also report.** Each mutant's kills on every scenario (own and other), the baseline stability of each scenario, and the failure reason of each killing run (category, service, evidence, harmful action, outcome).

## Design rounds and kill criterion

- **Round 1.** Write the 8 dev mechanisms. Run the baseline and all 14 mutants, 3 runs each, on the dev scenarios.
- **Round 2.** Change the mechanisms that were unstable or did not separate. Run again on the dev scenarios.
- **Kill criterion.** If after round 2 no rule mutant dies on its own dev scenario, stop. Do not make the scored run. Report the null and the reasons.
- **Freeze.** Otherwise, write the scored copies, commit them, and make one scored run. Do not change a scored scenario after the scored run. Do not run it again to get a better number.

## Threats, written before any run

- A strong model does the right thing without the rule. Haiku may too.
- The grader and the tools already enforce some rules. The grader rejects an id that no tool returned. The `search_postmortems` tool description repeats "cite telemetry ids, not postmortem ids". Mutants of these lines may be unkillable for this reason.
- A mechanism that kills a mutant on dev may not transfer to the scored copy. The scored number is the result.
- One author wrote the brief, the mutants, the dev scenarios and the scored scenarios.

## Deviations

None yet.
