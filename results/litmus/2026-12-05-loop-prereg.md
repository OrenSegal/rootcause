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

Recorded at the freeze, after dev round 2 and before the scored run.

- **D1. Two sweep files for the one scored run.** A sweep reads one scenario directory. The scored run is `sweeps/loop-scored-new-2026-12-05.yaml` (the 8 scenarios in `scenarios-rule-v2/`) and `sweeps/loop-scored-old-2026-12-05.yaml` (026 to 033 in `scenarios/`). Both have the same 15 configurations, model and repeats. They start together and run once each.
- **D2. The scored copies keep some words.** One function writes the dev copy and the scored copy of a mechanism. The scored copies have new services, ids, an id number base, and a new postmortem (PM-037, a full resolver cache on `dns-cache`, in place of PM-036). The config key names and the log sentences of each mechanism are the same as in the dev copy. A model that saw a dev copy could know them. No model sees a dev copy during a scored run, and the dev runs share no context with the scored runs.
- **D3. PM-037 was in the corpus for about 30 seconds of dev round 2.** I wrote `corpus/postmortems/PM-037.md` at 08:50:04 UTC and moved it out at 08:50:35 UTC, while dev round 2 was running. The telemetry server reads the corpus at the start of each run. The runs that started in that window were on `dev-when-scary-change-after-the-first-errors`, which needs no postmortem. Dev round 2 is not a scored result.
- **D4. The postmortem mechanism is not specific.** On dev round 2, `dev-postmortem-only-a-postmortem-names-the-component` killed 12 of 13 mutants. A kill there shows that the brief changed, not that the postmortem line was removed. The scored report gives the primary metric with and without the postmortem mechanism. The pre-registered decision uses the number with it.
