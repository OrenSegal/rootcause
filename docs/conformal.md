# Abstention with a precision guarantee: results

Registration: [conformal-prereg.md](conformal-prereg.md). Method: Learn then Test (Angelopoulos,
Bates, Candès, Jordan and Lei, arXiv:2110.01052, Section 3.2): exact binomial p-values, a fixed
sequence over confidence thresholds, delta = 0.05 split over five components (0.01 each).
Code: `application/conformal.py`, command `rootcause calibrate`. No model was called; every
number below is read from committed rows.

## Order of work

| step | time (UTC) | sha256 of conformal-prereg.md |
|---|---|---|
| registration written | 2026-12-11 21:04:39 | `9df13ce4bc03f49a978eeeccb9a85eada0d3cbba9c9a9110c4c29ffedf20699f` |
| deviation D1 added, before any dev or held-out number | 2026-12-11 21:08:17 | `8968fd88b7bdad319fe05f84d118829beb54aaf13836f42edf1a9faeebc14c69` |

Nothing was committed in between (the work was not asked to commit), so these are recorded
hashes and times, not commits. The registration has not changed since D1.

## Result: nothing is certified

At the primary alpha (0.05) and the secondary alpha (0.10), no rule and no cheap-model
threshold is certified on dev. Every component abstains, so as calibrated every case goes to
the strong model. This was the expected primary result (the registration showed that 51 dev
cases cannot certify anything at alpha 0.05).

Calibration on dev (`results/sweeps/ci-dev-brief-2026-11-23`, 51 cases, one run each):

| component | n | errors | p at alpha 0.05 | p at alpha 0.10 | needed (0 errors) at 0.05 / 0.10 |
|---|---|---|---|---|---|
| environment | 4 | 0 | 0.8145 | 0.6561 | 90 / 44 |
| docs_only | 2 | 0 | 0.9025 | 0.8100 | 90 / 44 |
| one_commit_named | 18 | 1 | 0.7735 | 0.4503 | 90 / 44 |
| matrix_minority | 12 | 0 | 0.5404 | 0.2824 | 90 / 44 |
| cheap, confidence >= 0.90 (first populated level) | 5 | 0 | 0.7738 | 0.5905 | 90 / 44 |

A component is certified at p <= 0.01. The cheap walk skipped 1.00 and 0.95 (no dev answer
stated them, deviation D1) and stopped at 0.90, where only 5 answers stand.

Robustness:

- Every p-value is 0.28 or more, so no split of delta would change the result: even all of
  delta = 0.05 on one component certifies nothing.
- D1 changes nothing: without it the walk stops at 1.00 (n = 0), with it at 0.90 (n = 5).

### On the held-out set (exploratory)

`results/sweeps/ci-test-2026-11-23`, 117 cases, 351 runs. The cases were read during the rule
audit, so nothing here is a test.

- **Guarantee and coverage.** Every component's reading is vacuous: coverage 0 of 351 runs,
  no precision to compare with 1 - alpha. A vacuous guarantee holds trivially; it says nothing.
- **Cost.** As calibrated, every run is answered by Opus after a Haiku run that is thrown away:
  97% balanced accuracy at $0.2144 per solved case, against $0.2038 for Opus alone at the same
  accuracy and 94.9% at $0.0344 for the ladder as the code runs it (rules held, Haiku kept on
  311 of 351 runs, 40 escalated). Under the guarantee the cheap rung is pure overhead, and the
  ladder should be Opus alone: 6 times the cost per solved case of today's ladder.
- **Anchor.** The "as the code runs today" replay printed by the same command reproduces the
  published exploratory figures (94.9%, $0.0344, 40 of 351 escalated), so the threshold
  plumbing did not change the default ladder.
- **D1 check.** 13 of 311 unflagged held-out cheap answers (4.2%) state a confidence above
  0.92, the highest seen on dev. With nothing certified it does not matter here; it bounds what
  D1 could cost a certified threshold.

### Not registered: what the dev rows say about a simpler test

All 48 dev cheap answers that the `change_without_commit` lint does not flag are correct (the 3
it flags are the dev errors). A single registered hypothesis, "accept every unflagged cheap
answer", would have given 0.90^48 = 0.0064, under 0.01, at alpha 0.10, and 0.95^48 = 0.085, not
under 0.01, at alpha 0.05. That test was not registered, and choosing it now, after seeing 48 of
48, would void the guarantee. It is also weak evidence: the escalating lint and the cite line
were chosen on these same dev answers, so the clean 48 is partly by construction. Descriptive,
no verdict attached: on the held-out set, 294 of 311 unflagged cheap answers are correct, 94.5%
(case bootstrap 91.0% to 97.6%).

The lesson for the next registration: with tens of calibration points, a fixed sequence that
starts at the most confident answers spends its one stop on a level with a handful of points.
A single pooled hypothesis (accept every unflagged answer), or delta split between that pooled
test and the top-down walk (the paper's multi-start variant of fixed-sequence testing), would not
have that problem.

## Reproduce

```bash
uv run rootcause calibrate results/sweeps/ci-dev-brief-2026-11-23 \
  --cheap haiku-5.5-high-cite --strong opus-5.5-high-cite --alpha 0.05 \
  --evaluate results/sweeps/ci-test-2026-11-23
uv run rootcause calibrate results/sweeps/ci-dev-brief-2026-11-23 \
  --cheap haiku-5.5-high-cite --strong opus-5.5-high-cite --alpha 0.10 \
  --evaluate results/sweeps/ci-test-2026-11-23
```

The dev check that the lint flags exactly the 3 dev errors (48 kept, 3 escalated; the lint
table shows 3 flagged, 3 wrong):

```bash
uv run rootcause ladder results/sweeps/ci-dev-brief-2026-11-23 \
  --cheap haiku-5.5-high-cite --strong opus-5.5-high-cite
```

Each `calibrate --evaluate` takes about 3 minutes (the rules run in memory on every case of both sweeps). Without
`--evaluate`, only the dev calibration is printed, in about 12 seconds. The command reports what
the calibration would set; it changes no state, `triage.STATES` included.

## What waits on live data

- **No frozen live set exists** (`benchmarks/live/` is absent on 2026-12-11), so the
  confirmatory test has not run. With nothing certified there is no threshold to confirm.
- **More calibration data.** The rules need 90 (alpha 0.05) or 44 (alpha 0.10) clean cases each
  where they fire first; the live dev parts are the place to collect them without touching the
  spent held-out set. A new registration, written before those cases are read, should fix the
  pooled hypothesis above, calibrate on live dev parts only, and leave the live test parts unread.
- **The ledger needs the cheap answer's confidence.** A live verdict records the lint flags and
  the rung, not the stated confidence, so no confidence threshold can be read on live data until
  that field is recorded.
