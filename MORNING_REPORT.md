# Morning report: the overnight session of 2026-12-05

This report covers the unattended session on OrenSegal/rootcause. Every number in it comes from a committed file, named next to it. Nothing was merged, tagged, published, listed or posted by the session.

## Pull requests

| package | branch | draft PR | CI |
|---|---|---|---|
| R0, the fine-tune branch | `claude/finetune-triage` | [#47](https://github.com/OrenSegal/rootcause/pull/47) | green; **merged into `main` during the night, not by this session** |
| R1, close the eval loop | `claude/legit-eval-loop` | [#51](https://github.com/OrenSegal/rootcause/pull/51) | see the PR |
| R2, the live ladder | `claude/legit-live-ladder` | [#48](https://github.com/OrenSegal/rootcause/pull/48) | green (after a merge of `main`, see below) |
| R3, the label audit kit | `claude/legit-label-audit` | [#49](https://github.com/OrenSegal/rootcause/pull/49) | green |
| R4, distribution | `claude/legit-distribution` | [#50](https://github.com/OrenSegal/rootcause/pull/50) | green |
| R5, the hostile review, and this report | `claude/legit-review` | [#52](https://github.com/OrenSegal/rootcause/pull/52) | see the PR |

PR #48 had a merge conflict with `main` after #47 was merged: both added a provider to `ProviderName` and to the `Engine` union. The session merged `main` into the branch and kept both providers. All other branches merge into `main` with no conflict.

## Model spend

The model runs went through the session's Claude subscription, not an API key. The amounts are what Claude Code reports at API list prices. The cap was $40, with a stop at $35.

| run | runs | list price | file |
|---|---|---|---|
| smoke test of the R1 sweep | 1 | $0.003 | (not kept) |
| R1 dev round 1 | 360 | $1.0346 | `results/sweeps/loop-dev-r1-2026-12-05/rows.jsonl` |
| R2 backfill, OrenSegal/rootcause, 30 days | 7 verdicts | $0.9047 | `monitor-backfill/ledger.jsonl` (PR #48) |
| R1 dev round 2 | 360 | $1.0619 | `results/sweeps/loop-dev-r2-2026-12-05/rows.jsonl` |
| R1 scored run | 720 | $2.0970 | `results/sweeps/loop-scored-{new,old}-2026-12-05/rows.jsonl` |
| **total** | | **$5.10** (12.8% of the cap) | |

## What ran, and the numbers

### R1: close the eval loop

- **Result: loop partly closed. 1 of 10 rule mutants died on its own new scored scenario. The old 026 to 033, in the same run, also killed 1 of 10. Before equals after.** The pre-registered rule: closed at 5 or more, partly closed at 1 to 4, not closed at 0. The kill is deleting the `no_incident` line, on all 3 runs of both new noinc copies and of 032 (`results/litmus/2026-12-05-loop.md`, PR #51).
- Pre-registration: commit 3292b00, 08:13:15 UTC, before the first run. Freeze: commit 7fb348a, 08:53:02 UTC, before the scored run. Deviations D1 to D4 were recorded at the freeze.
- Dev round 1: 1 of 10 own kills, 4 of 8 stable baselines. Dev round 2: 4 of 10, 8 of 8 stable (`results/litmus/2026-12-05-loop-dev-r{1,2}.md`). The kill criterion (stop if no own dev kill after round 2) did not trigger.
- **Dev overstated it.** Three of the four round-2 kills did not transfer. The scored rollback and postmortem copies lost a stable baseline (2 of 3 and 1 of 3), so those mutants could not be killed. Eight dev scenarios with three runs each cannot show that a mechanism is stable.
- Survivors on stable own scenarios: gather evidence, symptoms spread, check what changed when, cite exact ids. Haiku does the right thing without those lines.
- 1,440 runs, $4.19 at list price. 72 errors, all from the empty-brief mutant, which the API rejects.

### R2: the live ladder

- **Built.** `rootcause monitor run --provider ladder`: the rules, then Haiku 5.5 with the cite brief, then Opus 5.5 when the lint `change_without_commit` flags Haiku or Haiku gives no answer. A daily cap (`--daily-cap-usd`, default $1), a `--since` backfill, benchmark cases excluded, and per-verdict rung, cost, commit count and head commit in the ledger. `rootcause monitor dashboard` writes a static page (no script) with precision, coverage, abstention, cost per correct verdict and the label backlog, each with n and a 95% interval. `monitor.yml` runs the ladder when the secret `ANTHROPIC_API_KEY` exists and the rules otherwise, has a `backfill_since` dispatch input, and pushes the dashboard to the `monitor-ledger` branch.
- **Pre-registered** in `docs/monitor-live-prereg.md` (commit cca3aa0, 08:25:40 UTC, before the first live verdict): ladder against the commit-count rule, paired, at the first 100 labelled verdicts or day 90.
- **Backfill on the panel: not done.** The session's GitHub access reached only `orensegal/orensegal` and `orensegal/rootcause`. It could not read the 5 public panel repositories. The 20-repository panel and its reasons are in `docs/monitor.md`.
- **Backfill on OrenSegal/rootcause, 30 days** (`monitor-backfill/live.md`): 7 breaks. The ladder answered 7 of 7 (3 on Haiku, 4 on Opus) for $0.9047. The rules abstained on 7 of 7. 4 breaks were resolved, and the labeller dropped all 4 labels (2: the fix merged another branch; 2: no tested commit touched the fix's files). **Labelled n = 0. There is no precision number.**
- **Deviation D1, found by the backfill.** 4 of the 7 breaks had no commit under test. On each, Haiku said `change` with no commit, the lint fired, and Opus gave the same kind of answer: $0.88 of the $0.90. From D1 the ladder does not escalate when no commit is under test. It was recorded before any label with a class existed.

### R3: the label audit kit

- `scripts/audit_sheet.py` draws 40 cases, 10 from each class and split, seed 20261205, and writes `audit/sheet.html` and `audit/blank.csv`. The sheet shows the failed job and step, a log excerpt, the commits under test with their files, and what the next green run changed. It shows no label, class, category or label source. A test checks that the card does not change when the label fields change.
- `scripts/audit_score.py` gives Cohen's kappa with a 10,000-draw bootstrap interval, kappa without the "unsure" rows, commit agreement, and a table of disagreements.
- Thresholds, pre-registered in `audit/PREREGISTRATION.md`: kappa at least 0.8 is reliable; below 0.6 means the labels need a second review before any new claim.
- **The session labelled nothing.** No agreement number exists yet.

### R4: distribution

- **`rootcause demo`**: one command, no key, no clone. `uvx --from git+https://github.com/OrenSegal/rootcause@claude/legit-distribution rootcause demo` with an empty uv cache took 9.7 s, and the output is pasted in the README. The three cases were picked so that each answer passes, and the output says so.
- **Found: the tag `v0.3.0` does not exist.** The README and `docs/actions.md` told users to write `uses: OrenSegal/rootcause@v0.3.0`. That line fails today. PR #50 changes it to `@v0.4.0`.
- **0.4.0 prep**: the version, the CHANGELOG, `docs/release-notes-0.4.0.md`. `release.yml` already uses trusted publishing.
- **Marketplace**: GitHub lists only an `action.yml` at the root of a repository. The triage action is in `triage/`, so it cannot be listed from this repository. `marketplace/triage-action/` is a copy for a new repository.
- **Dogfood**: the triage workflow in this repository is read-only and now sets `comment: "false"`. A snippet for OrenSegal/litmus is in `docs/release.md`. The session could not read that repository.
- **Drafts, not posted**: `docs/posts/draft-writeup.md` (892 words) and `docs/posts/show-hn.md`.

## Nulls and cuts

- **R1: the loop did not close.** 1 of 10, not 5 of 10. The revised suite catches the same one rule as the old suite. Reported as the result; not run again.
- **R2 live precision: no number.** 0 labelled verdicts. The pre-registered readout needs 100.
- **R2 panel backfill: not done**, for lack of read access (above). Cut, not failed.
- **R3 kappa: no number.** It needs a person.
- **Marketplace listing of `triage/` from this repository: not possible.** Replaced by a copy for a new repository.
- **PyPI: not published.** The session must not tag.

## R5: the review, as a hostile senior eval engineer

Each item and its decision. "Fixed" items are in the PR named.

| # | finding | decision |
|---|---|---|
| 1 | The README called the commit-count rule "75% on the held-out set" (raw accuracy) next to tables in balanced accuracy (66%). | **Fixed** (R5): both numbers, with the source. |
| 2 | No committed code reproduced the two free baselines; they existed only as prose. | **Fixed** (R5): `scripts/ci_baselines.py`, and a test that pins the quoted numbers. |
| 3 | The README gave the ladder as "90%" and Opus as "98%" (pass rates) next to balanced-accuracy tables (91% and 97%). | **Fixed** (R5): labelled as pass rates, with both and the source file. |
| 4 | The README said `monitor.yml` "runs it each day". The workflow had 0 runs on 2026-12-05. | **Fixed** (R5): it says scheduled, with no runs yet. |
| 5 | The docs pinned `@v0.3.0`, a tag that does not exist. | **Fixed** (R4, #50). |
| 6 | The labels were never audited blind. | **Marked**, kit built (R3, #49). A person must fill the sheet. |
| 7 | The 10.8x ladder result is a replay of logged runs. | **Marked**; live comparison pre-registered (R2, #48). n = 0 so far. |
| 8 | The README said "The suite could not catch a broken prompt", with no attempt at a closed loop. | **Tested** (R1, #51): a pre-registered closed loop. The claim stays, now with three runs per cell: 1 of 10 rule lines is caught. README updated. |
| 9 | The demo cases are picked to pass. | **Marked** in the demo output and the README. |
| 10 | The postmortem dev mechanism killed 12 of 13 mutants: it detects "the brief changed", not "this line went". | **Marked** as deviation D4 in the R1 pre-registration; the scored report gives the metric with and without it. |
| 11 | The fine-tune study (merged in #47) was not in the README. | **Fixed** (R5): one line with its own hedges. |
| 12 | One author wrote the scenarios, corpus, rules and labels; the incident suite is synthetic, n = 25. | **Kept as marked.** The limitations in the README already say so. |
| 13 | About 30 stale remote branches. | **Not deleted.** Deleting branches is a person's call. |

## Human steps

1. **Review and merge**, in this order: #50 (distribution), #48 (live ladder), [#51](https://github.com/OrenSegal/rootcause/pull/51) (eval loop), #49 (audit kit), [#52](https://github.com/OrenSegal/rootcause/pull/52) (review). Each one is a draft: mark it ready first.
2. **Secrets and variables** (Settings, Secrets and variables, Actions):
   - Secret `ANTHROPIC_API_KEY`: turns on the ladder in `monitor.yml`. Without it the monitor runs the rules only.
   - Variable `MONITOR_REPOS`: the 20-repository string in `docs/monitor.md`.
   - Secret `MONITOR_TOKEN`: a fine-grained token with read access to Actions on those repositories. The default token reads only this repository.
3. **Dispatch the monitor once** after #48 is merged: Actions, monitor, Run workflow, `backfill_since` = `30d`, `max_new` = `50`. The daily cap is $1. Then publish the dashboard: Settings, Pages, Deploy from a branch, `monitor-ledger`, `/ (root)`.
4. **PyPI**: add the pending publisher with the fields in `docs/release.md` (project `rootcause-agent`, owner `OrenSegal`, repository `rootcause`, workflow `release.yml`, environment `pypi`), and create the `pypi` environment.
5. **Release**: publish the GitHub release `v0.4.0` from `main` with `docs/release-notes-0.4.0.md`. Then run `uvx --from rootcause-agent==0.4.0 rootcause demo`.
6. **Marketplace** (optional): the steps in `docs/release.md`, section 4.
7. **Label audit**: open `audit/sheet.html`, fill `audit/blank.csv` as `audit/filled.csv` without opening the labels, then run `uv run python scripts/audit_score.py audit/filled.csv --out audit/result.md`. The time per case is not known; the sheet asks you to record it.
8. **Litmus**: add the snippet in `docs/release.md`, section 5, to OrenSegal/litmus.
9. **Write-up**: read and edit `docs/posts/draft-writeup.md` (892 words) and `docs/posts/show-hn.md` before any posting. Nothing was posted.

## Resume bullets

- Built a pre-registered mutation-testing loop for an LLM agent's instructions that caught a dev-set overstatement before it became a claim: 4 of 10 rule deletions killed on dev, 1 of 10 on a frozen scored set of 720 graded runs, the same as the old suite (`results/litmus/2026-12-05-loop.md`).
- Took a replayed 10.8x cost result to a live, cost-capped triage ladder on real CI failures, with a pre-registered readout and a dashboard where every number carries n and an interval. The first backfill found that $0.88 of $0.90 went to escalations that could not help, and the rule was fixed before any labelled data existed (`docs/monitor-live-prereg.md`, deviation D1).
