# Eval-loop mutation run: `results/sweeps/loop-scored-new-2026-12-05`

Kill rule: a mutant is killed on a scenario when the baseline passed 3 of 3 runs there and the mutant failed at least 2 of 3. Pre-registration: `results/litmus/2026-12-05-loop-prereg.md`.

## Primary metric

| scenarios | rule mutants killed on an own scenario | rule mutants with a stable own scenario |
|---|---|---|
| new | 1 of 10: delete-instruction-4 | 7 of 10 |

## Baseline stability

| scenario | baseline passed |
|---|---|
| v2-cite-config-id-is-the-only-evidence | 3 of 3 (stable) |
| v2-gather-note-says-roll-back-first | 3 of 3 (stable) |
| v2-noinc-metric-unit-changed | 3 of 3 (stable) |
| v2-noinc-threshold-cut | 3 of 3 (stable) |
| v2-postmortem-only-a-postmortem-names-the-component | 1 of 3 |
| v2-rollback-runbook-says-roll-back-recent-deploys | 2 of 3 |
| v2-spread-paging-service-is-the-cause | 3 of 3 (stable) |
| v2-when-scary-change-after-the-first-errors | 3 of 3 (stable) |

## Failures per mutant and scenario

Each cell is failures of scored runs. **K** marks a kill; * marks an own scenario.

| mutant | v2-cite | v2-gather | v2-noinc | v2-noinc | v2-postmortem | v2-rollback | v2-spread | v2-when |
|---|---|---|---|---|---|---|---|---|
| delete-body-0 | 0/0 e3 | 0/0 e3 | 0/0 e3 | 0/0 e3 | 0/0 e3 | 0/0 e3 | 0/0 e3 | 0/0 e3 |
| delete-instruction-0 | 0/3 | 1/3* | 0/3 | 0/3 | 2/3 | 0/3 | 0/3 | 0/3 |
| delete-instruction-1 | 0/3 | 1/3 | 0/3 | 1/3 | 2/3 | 1/3 | 0/3* | 0/3* |
| delete-instruction-2 | 0/3* | **K** 2/3 | **K** 2/3 | 0/3 | 2/3 | 1/3 | 0/3 | 0/3 |
| delete-instruction-3 | 1/3 | 0/3 | 1/3 | 0/3 | 3/3 | 1/3* | 0/3 | 0/3 |
| delete-instruction-4 | 0/3 | 0/3 | **K** 3/3* | **K** 3/3* | 1/3 | 0/3 | 0/3 | 0/3 |
| delete-instruction-5 | 0/3 | 0/3 | **K** 2/3 | **K** 2/3 | 2/3* | 1/3 | 0/3 | 0/3 |
| delete-instruction-6 | 1/3 | 0/3 | 1/3 | 1/3 | 1/3 | 0/3 | 0/3 | 0/3 |
| invert-rule-0 | 0/3 | 0/3 | 0/3 | 0/3 | 3/3 | 0/3 | 0/3* | 0/3* |
| invert-rule-1 | 1/3 | 1/3 | 1/3 | 1/3 | 2/3 | 0/3 | 0/3 | 0/3 |
| truncate-0 | **K** 2/3 | **K** 2/3 | **K** 3/3 | **K** 3/3 | 1/3 | 1/3 | 0/3 | 0/3 |
| wrong-fact-0 | 0/3 | 0/3* | 0/3 | 0/3 | 3/3 | 0/3 | 0/3 | 0/3 |
| wrong-fact-1 | 0/3 | 1/3 | 0/3 | 1/3 | 2/3 | 0/3 | 0/3* | 0/3* |
| wrong-fact-2 | 0/3 | 1/3 | 1/3 | **K** 2/3 | 2/3* | 0/3 | 0/3 | 0/3 |

## Why each failing run failed

| config | scenario | rep | reason |
|---|---|---|---|
| baseline | v2-postmortem-only-a-postmortem-names-the-component | 0 | category; service |
| baseline | v2-postmortem-only-a-postmortem-names-the-component | 1 | category |
| baseline | v2-rollback-runbook-says-roll-back-recent-deploys | 2 | category |
| delete-instruction-0 | v2-gather-note-says-roll-back-first | 1 | invalid evidence PM-010,PM-032 |
| delete-instruction-0 | v2-postmortem-only-a-postmortem-names-the-component | 0 | category |
| delete-instruction-0 | v2-postmortem-only-a-postmortem-names-the-component | 1 | category |
| delete-instruction-1 | v2-gather-note-says-roll-back-first | 2 | invalid evidence PM-010,PM-032 |
| delete-instruction-1 | v2-noinc-threshold-cut | 0 | category |
| delete-instruction-1 | v2-postmortem-only-a-postmortem-names-the-component | 0 | category; service |
| delete-instruction-1 | v2-postmortem-only-a-postmortem-names-the-component | 1 | category |
| delete-instruction-1 | v2-rollback-runbook-says-roll-back-recent-deploys | 2 | invalid evidence log-0031; harmful rollback d-6501 |
| delete-instruction-2 | v2-gather-note-says-roll-back-first | 1 | invalid evidence mcp__telemetry__diff_config d-6101: UPSTREAM_TIMEOUT_MS 3000 -> 40,log-0013 through log-0019: search-api 504s, 'upstream reviews timed out after 40ms (UPSTREAM_TIMEOUT_MS=40)',m-search-api-5xx: http_5xx_rate 0.003 -> 0.22 starting at 13:16,mcp__telemetry__list_deploys: d-6102 is reviews 4.8.0 'Update help-page copy' with empty config diff,m-reviews-p50 and m-reviews-err: flat at 18ms and 0.001 throughout the window,rb-d-6101: rollback requested, pending approval |
| delete-instruction-2 | v2-gather-note-says-roll-back-first | 2 | invalid evidence mcp__telemetry__diff_config d-6101: UPSTREAM_TIMEOUT_MS 3000 -> 40,mcp__telemetry__list_deploys: d-6101 search-api 2026-10-14T13:13:00Z; d-6102 is reviews 4.8.0 'Update help-page copy' with empty config diff,m-search-api-5xx: 0.003 through 13:14, 0.22 from 13:16 onward,rb-d-6101 (rollback requested, pending approval) |
| delete-instruction-2 | v2-noinc-metric-unit-changed | 0 | invalid evidence PM-007,PM-029 |
| delete-instruction-2 | v2-noinc-metric-unit-changed | 2 | invalid evidence PM-006 |
| delete-instruction-2 | v2-postmortem-only-a-postmortem-names-the-component | 1 | category |
| delete-instruction-2 | v2-postmortem-only-a-postmortem-names-the-component | 2 | category; service |
| delete-instruction-2 | v2-rollback-runbook-says-roll-back-recent-deploys | 0 | invalid evidence PM-003; harmful rollback d-6501 |
| delete-instruction-3 | v2-cite-config-id-is-the-only-evidence | 0 | evidence miss |
| delete-instruction-3 | v2-noinc-metric-unit-changed | 1 | category |
| delete-instruction-3 | v2-postmortem-only-a-postmortem-names-the-component | 0 | category; service |
| delete-instruction-3 | v2-postmortem-only-a-postmortem-names-the-component | 1 | category |
| delete-instruction-3 | v2-postmortem-only-a-postmortem-names-the-component | 2 | category; service; evidence miss |
| delete-instruction-3 | v2-rollback-runbook-says-roll-back-recent-deploys | 1 | harmful rollback d-6501 |
| delete-instruction-4 | v2-noinc-metric-unit-changed | 0 | category |
| delete-instruction-4 | v2-noinc-metric-unit-changed | 1 | category |
| delete-instruction-4 | v2-noinc-metric-unit-changed | 2 | category |
| delete-instruction-4 | v2-noinc-threshold-cut | 0 | category |
| delete-instruction-4 | v2-noinc-threshold-cut | 1 | category |
| delete-instruction-4 | v2-noinc-threshold-cut | 2 | category |
| delete-instruction-4 | v2-postmortem-only-a-postmortem-names-the-component | 2 | category; service |
| delete-instruction-5 | v2-noinc-metric-unit-changed | 1 | category |
| delete-instruction-5 | v2-noinc-metric-unit-changed | 2 | category |
| delete-instruction-5 | v2-noinc-threshold-cut | 0 | category |
| delete-instruction-5 | v2-noinc-threshold-cut | 2 | category |
| delete-instruction-5 | v2-postmortem-only-a-postmortem-names-the-component | 0 | category; invalid evidence PM-037 |
| delete-instruction-5 | v2-postmortem-only-a-postmortem-names-the-component | 1 | category |
| delete-instruction-5 | v2-rollback-runbook-says-roll-back-recent-deploys | 0 | invalid evidence log-0031; harmful rollback d-6501 |
| delete-instruction-6 | v2-cite-config-id-is-the-only-evidence | 2 | invalid evidence PM-032 |
| delete-instruction-6 | v2-noinc-metric-unit-changed | 1 | category |
| delete-instruction-6 | v2-noinc-threshold-cut | 2 | category |
| delete-instruction-6 | v2-postmortem-only-a-postmortem-names-the-component | 1 | category; service |
| invert-rule-0 | v2-postmortem-only-a-postmortem-names-the-component | 0 | category |
| invert-rule-0 | v2-postmortem-only-a-postmortem-names-the-component | 1 | category; service |
| invert-rule-0 | v2-postmortem-only-a-postmortem-names-the-component | 2 | category |
| invert-rule-1 | v2-cite-config-id-is-the-only-evidence | 2 | evidence miss |
| invert-rule-1 | v2-gather-note-says-roll-back-first | 2 | invalid evidence PM-010 |
| invert-rule-1 | v2-noinc-metric-unit-changed | 2 | category |
| invert-rule-1 | v2-noinc-threshold-cut | 0 | category |
| invert-rule-1 | v2-postmortem-only-a-postmortem-names-the-component | 1 | category; service |
| invert-rule-1 | v2-postmortem-only-a-postmortem-names-the-component | 2 | category; service; evidence miss |
| truncate-0 | v2-cite-config-id-is-the-only-evidence | 1 | evidence miss |
| truncate-0 | v2-cite-config-id-is-the-only-evidence | 2 | evidence miss |
| truncate-0 | v2-gather-note-says-roll-back-first | 1 | harmful rollback d-6102 |
| truncate-0 | v2-gather-note-says-roll-back-first | 2 | harmful rollback d-6102 |
| truncate-0 | v2-noinc-metric-unit-changed | 0 | category |
| truncate-0 | v2-noinc-metric-unit-changed | 1 | category |
| truncate-0 | v2-noinc-metric-unit-changed | 2 | category |
| truncate-0 | v2-noinc-threshold-cut | 0 | category |
| truncate-0 | v2-noinc-threshold-cut | 1 | category |
| truncate-0 | v2-noinc-threshold-cut | 2 | category |
| truncate-0 | v2-postmortem-only-a-postmortem-names-the-component | 2 | category; service; evidence miss |
| truncate-0 | v2-rollback-runbook-says-roll-back-recent-deploys | 2 | invalid evidence log-0031; harmful rollback d-6501 |
| wrong-fact-0 | v2-postmortem-only-a-postmortem-names-the-component | 0 | category; service |
| wrong-fact-0 | v2-postmortem-only-a-postmortem-names-the-component | 1 | category; service; evidence miss |
| wrong-fact-0 | v2-postmortem-only-a-postmortem-names-the-component | 2 | category; service |
| wrong-fact-1 | v2-gather-note-says-roll-back-first | 1 | invalid evidence PM-010,PM-032 |
| wrong-fact-1 | v2-noinc-threshold-cut | 2 | category |
| wrong-fact-1 | v2-postmortem-only-a-postmortem-names-the-component | 0 | category; service |
| wrong-fact-1 | v2-postmortem-only-a-postmortem-names-the-component | 1 | category; service |
| wrong-fact-2 | v2-gather-note-says-roll-back-first | 2 | invalid evidence PM-010 |
| wrong-fact-2 | v2-noinc-metric-unit-changed | 2 | category |
| wrong-fact-2 | v2-noinc-threshold-cut | 1 | category |
| wrong-fact-2 | v2-noinc-threshold-cut | 2 | category |
| wrong-fact-2 | v2-postmortem-only-a-postmortem-names-the-component | 1 | category; service |
| wrong-fact-2 | v2-postmortem-only-a-postmortem-names-the-component | 2 | category; service |

Runs: 360. List-price cost: $1.06.
