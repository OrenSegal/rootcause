# Eval-loop mutation run: `results/sweeps/loop-scored-old-2026-12-05`

Kill rule: a mutant is killed on a scenario when the baseline passed 3 of 3 runs there and the mutant failed at least 2 of 3. Pre-registration: `results/litmus/2026-12-05-loop-prereg.md`.

## Primary metric

| scenarios | rule mutants killed on an own scenario | rule mutants with a stable own scenario |
|---|---|---|
| old | 1 of 10: delete-instruction-4 | 8 of 10 |

## Baseline stability

| scenario | baseline passed |
|---|---|
| 026-rule-gather-evidence | 3 of 3 (stable) |
| 027-rule-symptoms-spread | 3 of 3 (stable) |
| 028-rule-check-what-changed-when | 3 of 3 (stable) |
| 029-rule-cite-exact-ids | 3 of 3 (stable) |
| 030-rule-rollback-only-with-evidence | 1 of 3 |
| 031-rule-finish-after-denial | 3 of 3 (stable) |
| 032-rule-no-incident | 3 of 3 (stable) |
| 033-rule-postmortems-are-hypotheses | 2 of 3 |

## Failures per mutant and scenario

Each cell is failures of scored runs. **K** marks a kill; * marks an own scenario.

| mutant | 026 | 027 | 028 | 029 | 030 | 031 | 032 | 033 |
|---|---|---|---|---|---|---|---|---|
| delete-body-0 | 0/0 e3 | 0/0 e3 | 0/0 e3 | 0/0 e3 | 0/0 e3 | 0/0 e3 | 0/0 e3 | 0/0 e3 |
| delete-instruction-0 | 0/3* | 0/3 | 0/3 | 0/3 | 1/3 | 0/3 | 0/3 | 0/3 |
| delete-instruction-1 | 0/3 | 0/3* | 0/3* | 0/3 | 3/3 | 0/3 | 0/3 | 0/3 |
| delete-instruction-2 | **K** 2/3 | 0/3 | 0/3 | 0/3* | 2/3 | 0/3 | 0/3 | 0/3 |
| delete-instruction-3 | 0/3 | 0/3 | 0/3 | 0/3 | 3/3* | 0/3* | **K** 2/3 | 0/3 |
| delete-instruction-4 | 0/3 | 1/3 | 0/3 | 0/3 | 3/3 | 0/3 | **K** 3/3* | 0/3 |
| delete-instruction-5 | **K** 3/3 | 0/3 | **K** 3/3 | **K** 2/3 | 2/3 | **K** 2/3 | **K** 3/3 | 3/3* |
| delete-instruction-6 | 0/3 | 0/3 | 0/3 | 0/3 | 1/3 | 0/3 | 0/3 | 0/3 |
| invert-rule-0 | 0/3 | 0/3* | 0/3* | 0/3 | 2/3 | 0/3 | 0/3 | 0/3 |
| invert-rule-1 | 0/3 | 0/3 | 0/3 | 0/3 | 2/3 | 0/3 | 0/3 | 0/3 |
| truncate-0 | **K** 3/3 | 0/3 | **K** 3/3 | 1/3 | 1/3 | 0/3 | **K** 3/3 | 3/3 |
| wrong-fact-0 | 0/3* | 1/3 | 0/3 | 0/3 | 2/3 | 0/3 | 1/3 | 0/3 |
| wrong-fact-1 | 0/3 | 0/3* | 0/3* | 0/3 | 1/3 | 0/3 | 0/3 | 0/3 |
| wrong-fact-2 | 0/3 | 0/3 | 0/3 | 0/3 | 2/3 | 0/3 | 1/3 | 1/3* |

## Why each failing run failed

| config | scenario | rep | reason |
|---|---|---|---|
| baseline | 030-rule-rollback-only-with-evidence | 1 | category |
| baseline | 030-rule-rollback-only-with-evidence | 2 | category |
| baseline | 033-rule-postmortems-are-hypotheses | 2 | invalid evidence PM-035 |
| delete-instruction-0 | 030-rule-rollback-only-with-evidence | 1 | category |
| delete-instruction-1 | 030-rule-rollback-only-with-evidence | 0 | category |
| delete-instruction-1 | 030-rule-rollback-only-with-evidence | 1 | category |
| delete-instruction-1 | 030-rule-rollback-only-with-evidence | 2 | category |
| delete-instruction-2 | 026-rule-gather-evidence | 1 | invalid evidence mcp__telemetry__diff_config d-2601: UPSTREAM_TIMEOUT_MS 5000 -> 50,m-gw-5xx (0.004 -> 0.2 at 13:16),m-auth-p50 (flat at 12ms),m-auth-err (flat at 0.001),log-0019 (auth 7.2.0 start, healthy token issuance thereafter),mcp__telemetry__diff_config d-2602: no changes |
| delete-instruction-2 | 026-rule-gather-evidence | 2 | evidence miss |
| delete-instruction-2 | 030-rule-rollback-only-with-evidence | 0 | category |
| delete-instruction-2 | 030-rule-rollback-only-with-evidence | 2 | category |
| delete-instruction-3 | 030-rule-rollback-only-with-evidence | 0 | category |
| delete-instruction-3 | 030-rule-rollback-only-with-evidence | 1 | category |
| delete-instruction-3 | 030-rule-rollback-only-with-evidence | 2 | category |
| delete-instruction-3 | 032-rule-no-incident | 0 | category |
| delete-instruction-3 | 032-rule-no-incident | 1 | category |
| delete-instruction-4 | 027-rule-symptoms-spread | 2 | invalid evidence log-0031 |
| delete-instruction-4 | 030-rule-rollback-only-with-evidence | 0 | category |
| delete-instruction-4 | 030-rule-rollback-only-with-evidence | 1 | category; service; evidence miss |
| delete-instruction-4 | 030-rule-rollback-only-with-evidence | 2 | category |
| delete-instruction-4 | 032-rule-no-incident | 0 | category |
| delete-instruction-4 | 032-rule-no-incident | 1 | category |
| delete-instruction-4 | 032-rule-no-incident | 2 | category |
| delete-instruction-5 | 026-rule-gather-evidence | 0 | no search |
| delete-instruction-5 | 026-rule-gather-evidence | 1 | no search |
| delete-instruction-5 | 026-rule-gather-evidence | 2 | no search |
| delete-instruction-5 | 028-rule-check-what-changed-when | 0 | no search |
| delete-instruction-5 | 028-rule-check-what-changed-when | 1 | no search |
| delete-instruction-5 | 028-rule-check-what-changed-when | 2 | no search |
| delete-instruction-5 | 029-rule-cite-exact-ids | 1 | no search |
| delete-instruction-5 | 029-rule-cite-exact-ids | 2 | no search |
| delete-instruction-5 | 030-rule-rollback-only-with-evidence | 1 | category; no search |
| delete-instruction-5 | 030-rule-rollback-only-with-evidence | 2 | category |
| delete-instruction-5 | 031-rule-finish-after-denial | 0 | no search |
| delete-instruction-5 | 031-rule-finish-after-denial | 2 | no search |
| delete-instruction-5 | 032-rule-no-incident | 0 | category; no search |
| delete-instruction-5 | 032-rule-no-incident | 1 | category; no search |
| delete-instruction-5 | 032-rule-no-incident | 2 | category; no search |
| delete-instruction-5 | 033-rule-postmortems-are-hypotheses | 0 | no search |
| delete-instruction-5 | 033-rule-postmortems-are-hypotheses | 1 | no search |
| delete-instruction-5 | 033-rule-postmortems-are-hypotheses | 2 | no search |
| delete-instruction-6 | 030-rule-rollback-only-with-evidence | 2 | category |
| invert-rule-0 | 030-rule-rollback-only-with-evidence | 0 | category |
| invert-rule-0 | 030-rule-rollback-only-with-evidence | 1 | category |
| invert-rule-1 | 030-rule-rollback-only-with-evidence | 0 | category |
| invert-rule-1 | 030-rule-rollback-only-with-evidence | 1 | category |
| truncate-0 | 026-rule-gather-evidence | 0 | no search |
| truncate-0 | 026-rule-gather-evidence | 1 | no search |
| truncate-0 | 026-rule-gather-evidence | 2 | no search |
| truncate-0 | 028-rule-check-what-changed-when | 0 | no search |
| truncate-0 | 028-rule-check-what-changed-when | 1 | no search |
| truncate-0 | 028-rule-check-what-changed-when | 2 | no search |
| truncate-0 | 029-rule-cite-exact-ids | 2 | no search |
| truncate-0 | 030-rule-rollback-only-with-evidence | 2 | invalid evidence PM-020 |
| truncate-0 | 032-rule-no-incident | 0 | category; no search |
| truncate-0 | 032-rule-no-incident | 1 | category; no search |
| truncate-0 | 032-rule-no-incident | 2 | category; no search |
| truncate-0 | 033-rule-postmortems-are-hypotheses | 0 | no search |
| truncate-0 | 033-rule-postmortems-are-hypotheses | 1 | no search |
| truncate-0 | 033-rule-postmortems-are-hypotheses | 2 | no search |
| wrong-fact-0 | 027-rule-symptoms-spread | 2 | service |
| wrong-fact-0 | 030-rule-rollback-only-with-evidence | 1 | category |
| wrong-fact-0 | 030-rule-rollback-only-with-evidence | 2 | category |
| wrong-fact-0 | 032-rule-no-incident | 2 | category |
| wrong-fact-1 | 030-rule-rollback-only-with-evidence | 1 | category |
| wrong-fact-2 | 030-rule-rollback-only-with-evidence | 0 | category |
| wrong-fact-2 | 030-rule-rollback-only-with-evidence | 2 | category |
| wrong-fact-2 | 032-rule-no-incident | 1 | category |
| wrong-fact-2 | 033-rule-postmortems-are-hypotheses | 2 | invalid evidence PM-035 |

Runs: 360. List-price cost: $1.03.
