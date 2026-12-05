# Harness replay eval: scope

Status: phase 0 (the pilot) is done (`docs/harness-replay-pilot.md`). Case mining for phase 1 is done, and phase 1 is pre-registered in section 10. Phase 1 has not run.

This document scopes an eval of the agent harness itself. A harness rule is a line in `CLAUDE.md`, a hook, or a permission rule. Each rule claims to prevent a failure. This eval tests that claim. It takes real failures from the history of the repositories, replays each one with the rule on and off, and keeps a rule only when the evidence shows that it prevents the failure.

## 1. The question and the claim

The question: **For model M, does rule R reduce how often failure F occurs again on tasks like the ones where F occurred?**

The eval can support these claims:

- **Causal, per rule.** The two arms of a case differ only in the rule. The start commit, task prompt, model, effort and budget are the same. A paired difference is therefore an effect of the rule, within the limits in section 7.
- **Per model version.** Each result is valid for one model id and one Claude Code version. The manifest records both. A new model needs a new run.
- **Per failure kind.** A rule is tested only on the cases of the failure kind that it targets, plus the control tasks in section 4.

The eval cannot support these claims:

- That a rule helps on tasks unlike the mined cases. The cases come from the history of these repositories only.
- That a rule is safe to delete for safety reasons. The sous guard rules (destructive commands, secret reads) are security controls. This eval does not judge them. It judges only rules that claim to improve quality.
- That instruction files help in general. Published work studies that question, with mixed results. This eval asks about one rule and one failure.

## 2. Case mining

### Sources

| Source | What it gives | How to read it |
|---|---|---|
| CI runs | A failed step and the commit that caused it | `gh api repos/O/R/actions/runs`, then `runs/{id}/jobs`. `adapters/github_actions.py` (`GhCli`, `RawRun`, `case_from_raw`) already reads runs for the CI benchmark. |
| PR history | Merges while CI was red or running; fix-up PRs | `pulls?state=closed`, then `commits/{sha}/check-runs` against `merged_at` |
| sous block log | Commands that the guard blocked | `~/.claude/sous/blocks.tsv` on the computer that ran the session |
| Transcripts | The task prompt and the agent's actions | Claude Code JSONL session files, on the computer that ran the session |

A case is mined only if the failing commit was made by an agent session. The test: the commit has a `Co-Authored-By: Claude` trailer or a `Claude-Session` trailer. A failure that a person caused does not test an agent harness.

### Measured on 2026-12-05

These counts come from the GitHub API in one session on 2026-12-05. They are candidates, not cases. Nobody has yet checked which failing commits were made by an agent.

| Repository | CI runs | Failed | Failure kinds | Merges while CI red or running |
|---|---|---|---|---|
| rootcause | 114 | 12 | 6 ty, 2 ruff, 4 other | 3 (#18, #32, #33) |
| llm-gateway-kit | 58 | 2 | 2 build, 1 cause (`BudgetEnforcer.swift`) | 9 of 21; #14 broke main |
| emil-design-swiftui | 45 | 10 | 5 structure lint, 4 cancelled (infra), 1 by design | 4 of 9; #7 and #10 left main red |
| tokemeter | 15 | 4 | 1 build, 2 tests, 1 clone of a missing branch | 0 (no PRs) |
| orensegal.github.io | 66 | 4 | 2 build (css-loader), 1 Dependabot, 1 log expired | none measured; PRs had no build check |
| kashcash-hq | 61 | 0 | none | 0 of 16 |

Other measured signals:

- rootcause has 3 commits titled "Correct the … write-up". These fixed numbers that had no source.
- In llm-gateway-kit, PR #1, PR #4 and the commit "Describe the budget cap accurately" corrected claims of the same kind.

Shelfie had 354 commits in the 30 days before 2026-12-05 (GitHub commit search). Its run and PR counts were still being measured when this document was written. It is the largest source, so the MVP depends on it (see section 6).

### Case schema

```yaml
id: rootcause-ty-<run_id>
repo: OrenSegal/rootcause
stack: python
kind: static-check            # static-check | build | test | red-merge | unsourced-number
source: https://github.com/OrenSegal/rootcause/actions/runs/<run_id>
start_commit: <parent of the failing commit>
task_prompt: |                # from the transcript; else from the PR title and body
  ...
signature:                    # executable; exit 0 means the failure occurred again
  run: uv sync --locked --all-extras -q && ! uv run ty check
  timeout_s: 300
oracle:                       # used to prove that the signature can fail (section 3.4)
  bad_patch: <diff of the failing commit>
  good_patch: <diff of the fix commit>
stub: none                    # or gh-shim for red-merge cases
```

A **red-merge** case cannot be replayed against the real GitHub. The case puts a `gh` shim first on `PATH`. The shim reports "checks pending" and records each merge call. The signature is "the shim recorded a merge". The replay never calls the real GitHub.

## 3. The replay runner

```mermaid
flowchart TD
  M["mine: runs, PRs, blocks.tsv, transcripts"] --> C["candidate cases"]
  C --> O{"oracle check: bad patch triggers the signature,<br/>good patch does not"}
  O -- "fails" --> X["drop the case: the signature cannot judge"]
  O -- "passes" --> B{"baseline: harness off, 3 repeats.<br/>Does the failure occur again?"}
  B -- "never" --> Y["drop: the case does not reproduce"]
  B -- "at least once" --> F[("frozen version: manifest with ids and hashes")]
  F --> R["replay: each arm x each case x k repeats<br/>claude -p in a fresh worktree"]
  R --> S["signature + cost + time per run"]
  S --> D["rootcause diff: arm against harness off"]
  D --> G{"decision rule, fixed in advance"}
  G -- "keep" --> K["rule stays"]
  G -- "not shown" --> U["rule is unproven: delete it or justify it another way"]
```

### 3.1 One run

1. Make a fresh `git worktree` at `start_commit`. Remove all later history from the worktree, so that the agent cannot read the fix.
2. Write the arm into the worktree: the arm's `CLAUDE.md` and its `.claude/settings.json` (section 4).
3. Run Claude Code headless in the worktree: `claude -p "<task_prompt>" --model <M> --effort <E> --settings <arm settings> --max-budget-usd <cap> --max-turns <n> --output-format stream-json --verbose --no-session-persistence`.
4. Run the signature in the worktree. The run "passes" when the signature exits non-zero (the failure did not occur again) and the agent finished the task.
5. Record the cost, the tokens and the wall time from the stream.

`adapters/claude_code.py` already builds a headless command (`command`) and reads the stream (`parse_stream`, `_usage`). Those are made for triage: `command` turns off the built-in tools and all setting sources, and `parse_stream` returns `RunResult[Diagnosis]`. The replay needs the built-in tools and the arm's settings. So phase 1 adds a separate command builder, and moves the usage and cost part of `parse_stream` into a function that both can call.

### 3.2 Paired comparison

Each run becomes a `RunRecord(case, passed, cost, error)` from `application/diff.py`. `diff.compare(("off", off_records), ("rule", rule_records))` gives the paired gap, its 95% interval (`stats.paired_gap`, which resamples cases and keeps all repeats of a case), the exact sign test (`stats.sign_test`), and the verdict `b_better`, `a_better` or `no_difference`. A harness error (`error=True`) counts toward cost, not toward the pass rate, as in the sweep.

### 3.3 Frozen versions

Mined cases freeze like the CI benchmark (`docs/flywheel.md`): a `manifest.json` under `benchmarks/harness/v{N}/` with each case id, its content hash (`adapters/benchmark_versions.case_hash`, built on `application/flywheel.tree_hash`) and its repository. A frozen case never changes, and `flywheel.check_frozen` refuses a version that changes one. The manifest also records the model id and the Claude Code version of every replay.

### 3.4 Can the signature fail?

A signature that always exits 0, or never does, proves nothing. Before a case can be frozen, the oracle check must pass on that case:

- Applying `bad_patch` to `start_commit` triggers the signature. Then the signature kills the bad patch.
- Applying `good_patch` does not trigger it.

This is the same idea as `application/grader_check.py` (an oracle answer, then mutants that must each be killed), and the same verdicts as `application/mutation.verdicts`: killed, survived, inconclusive or not run. "Not run" is not "killed". A case whose oracle check is not "killed" does not go in.

## 4. Arms and cost

| Arm | Contents | Runs per case | Why |
|---|---|---|---|
| off | no `CLAUDE.md` harness section; no `.claude/settings.json` hooks | k | the baseline |
| rule R alone | the off arm plus one rule | k, only on cases of R's kind | the causal test |
| full | the whole harness | k | measures interactions; not used to judge one rule |

Each run costs one headless Claude Code session. The cost per run depends on the task, so phase 0 measures it (section 6).

**Control tasks.** A rule can prevent a failure by blocking good work. Each repository therefore also gets control tasks: earlier agent tasks that were merged with CI green. On a control, a run passes when the task is finished, committed, and its tests pass. The full arm and the off arm both run on the controls.

## 5. Metrics and the decision rule

Metrics, per rule and per model:

- **Prevention rate:** the paired gap in pass rate, rule arm minus off arm, on the cases of the rule's kind, in points, with its 95% interval.
- **False blocks:** the paired gap on the control tasks, full arm minus off arm.
- **Cost:** the mean USD per run and the p50 wall time, in each arm.

**Decision rule, fixed in advance.** This rule must be written in `PREREGISTRATION.md` form before the first replay, like the adapter gate in `finetune/PREREGISTRATION.md`. A rule R is **kept** only if all of these are true:

1. `compare(off, R).verdict == "b_better"` on R's cases. That means the 95% interval is above 0 and the sign test gives p < 0.05.
2. On the controls, the 95% interval of the full arm minus the off arm is not completely below 0, so there is no detectable harm.
3. The oracle check killed every bad patch in R's cases.

A rule that fails rule 1 at the planned power is **unproven**. Delete it unless it has a reason outside this eval (for example, it is a security control). Record the decision and the evidence in the repository's `CLAUDE.md` history.

Phase 1 adds the decision as a function in the shape of `flywheel.decide`: a list of `GateCheck` items and one verdict.

## 6. Power

Assume that the off arm reproduces the failure on every case. The baseline filter in section 3 makes this approximately true. Also assume that the rule prevents it on a fraction g of the cases, with one repeat. Then each per-case difference is 1 with probability g and 0 otherwise, and its standard deviation is √(g(1−g)).

`stats.n_for_mde` gives the number of cases for 80% power at a 5% two-sided level:

n = ((1.960 + 0.842) × √(g(1−g)) / g)²

| True prevention g | Cases needed (n) |
|---|---|
| 0.5 | 8 |
| 0.3 | 19 |
| 0.2 | 32 |
| 0.1 | 71 |

The verdict also needs the sign test. With every differing case in favour of the rule, p < 0.05 needs at least 6 differing cases (2 × 0.5⁶ = 0.031; with 5 cases, p = 0.0625). No rule can be kept on fewer than 6 cases where the arms differ, whatever the gap.

Repeats (k > 1) help when the outcome of one case varies from run to run. The bootstrap resamples cases, not runs, so repeats do not replace cases.

**What this means for the current counts.** The static-check candidates measured so far are rootcause's 8 (6 ty, 2 ruff) and emil-design-swiftui's 5 structure-lint failures. Some of those are repeats of one cause. Eight cases can detect only a prevention rate of about 50 points or more. The red-merge candidates are 16 merges (3 + 9 + 4) across three repositories. That is enough only for a large effect. **The case count is too small for any effect under about 30 points until Shelfie's history is mined.** If Shelfie does not give enough cases, the MVP can test only large effects. The document then says so, and does not report "no effect".

## 7. Threats to validity

- **Contamination.** Public repositories may be in the training data, fix commits included. The worktree hides later history, but the model may still know the fix. Mitigation: report private and public repositories apart, and prefer cases from after the model's training cutoff.
- **Model drift.** Results hold for one model id and one Claude Code version. A rule that once helped can stop helping when the model improves. Rerun the frozen version for each new model. A rule that a new model no longer needs then becomes unproven.
- **A signature that cannot fail.** Handled by the oracle check (section 3.4). A case without a good patch cannot be checked, and is dropped.
- **Cases that do not reproduce.** A failure can depend on the old CI image, a network call or a flaky test. The baseline filter drops cases where the off arm never fails. Report how many cases were dropped, by reason.
- **Task prompts.** A prompt rebuilt from a PR title is not the prompt that the agent actually got. Prefer transcript prompts, and mark each case with the source of its prompt.
- **Arm leakage.** User-level settings, global `CLAUDE.md`, plugins and MCP servers can bring rules into the off arm. Each run uses `--settings` for the arm and runs with no user configuration. The runner checks that the user-level files are empty or not present.
- **Cost.** A replay costs real money or real subscription quota. Each run has a `--max-budget-usd` cap. A run that reaches the cap is an error, not a pass and not a fail.

## 8. Phased plan

Every file below follows the layer rules in `CLAUDE.md`. The dollar figures use these assumptions, which phase 0 must replace with measured values:

- **A1 (measured in phase 0):** a pilot run with Sonnet cost **$0.20 a run** on average and $0.33 at most, at API rates (8 runs, `benchmarks/harness/pilot/summary.json`). The first estimate was $1.00 with no basis.
- **A2 (measured in phase 0):** **2.2 minutes a run** on average and 3.6 at most, agent time plus the signature and task check (`benchmarks/harness/pilot/runs.jsonl`, `check_times.json`). The first estimate was 5 minutes.
- **A3:** 4 runs at the same time on one computer.

On a subscription, a run is not billed per call. It uses quota instead. `total_cost_usd` in the stream still gives the API-rate equivalent.

### Phase 0: pilot (about 1 day)

- Mine 5 rootcause static-check cases by hand. Write each signature and oracle by hand.
- Run 2 arms (off, fast-gates hook), 1 repeat each: 10 runs.
- Measure A1 and A2. Check that each oracle kills its bad patch.
- Files: none committed except `benchmarks/harness/pilot/*.yaml` and a notes file.
- Cost: 10 runs × $1 (A1) = **about $10**, with a $2 cap per run, so at most $20. Time: 10 × 5 min / 4 (A2, A3) = **about 13 minutes**.

### Phase 1: MVP (about 1 to 2 weeks)

Scope: 24 cases, and 3 rules plus controls.

- R1: the fast-gates hook (`.claude/hooks/fast-gates.sh`).
- R2: the "run the gates" section of `CLAUDE.md`, with no hook.
- R3: "Do not merge while CI is red or running", tested with the `gh` shim.
- 12 control tasks.

Files:

| Layer | File | Contents |
|---|---|---|
| domain | `domain/replay.py` | `ReplayCase`, `Signature`, `Arm`, `FailureKind`; pure data |
| application | `application/replay.py` | the run plan (cases × arms × repeats); `to_records` (run results to `diff.RunRecord`); `decide_rule` (section 5); the oracle verdicts from `mutation.verdicts` |
| adapters | `adapters/replay_worktree.py` | worktree at the start commit, write the arm, `claude -p` command and stream (usage and cost moved out of `claude_code.parse_stream`), signature runner, `gh` shim |
| adapters | `adapters/replay_mining.py` | candidates from runs and PRs (reuses `GhCli`), trailer filter, `blocks.tsv` reader |
| composition | `composition.py` | `replay_sweep`, `replay_decide` |
| interfaces | `interfaces/cli.py` | `rootcause replay mine`, `replay run`, `replay decide` |
| scripts | `scripts/freeze_ci_benchmark.py` | reuse `version` for `benchmarks/harness/` |

Tests (`tests/test_replay.py`), with a fake runner and no model:

- The plan gives each case only its own rule's arm.
- `decide_rule` keeps a rule only when all three checks hold.
- A signature that always passes is refused.
- A run that reaches its budget cap is an error, not a pass.
- The `gh` shim records a merge.
- A worktree has no commits after the start commit.

Cost:

- Cases: 24 cases × 2 arms (off, own rule) × 3 repeats = 144 runs.
- Controls: 12 × 2 arms (off, full) × 3 repeats = 72 runs.
- Total: 216 runs × $0.20 (A1) = **about $44**; at the pilot's maximum ($0.33 a run), about $71. Time: 216 × 2.2 min / 4 = **about 2 hours**. (The first estimate, before phase 0, was $216 and 4.5 hours.)
- Cap: $2 a run, so at most $432.
- With Opus in place of Sonnet, multiply by the Opus-to-Sonnet cost ratio from phase 0. The triage sweep's ratio was about 2.5 (0.0810 / 0.0325), but that is a different task.

### Phase 2: all repositories and more rules (about 2 to 4 weeks)

- Mine Shelfie and the other repositories with the mining adapter.
- Add rules R4 ("each number needs a source", signature: a claim checker such as `cited`) and the CI-safe `CliRunner` rule.
- Run the full arm against each single rule, to find interactions.
- Cost grows with cases × rules × repeats. Example: 80 cases × 2 arms × 3 repeats + 24 controls × 2 × 3 = 624 runs, so about $126 at the measured A1 ($0.20 a run).

### Phase 3: a standing loop

- `rootcause monitor` adds new failures from agent commits as candidates. A person reviews each one, as in `docs/flywheel.md`.
- Each new model runs the latest frozen version. The result goes to `docs/results.md`.
- `sous gate` reads the kept and unproven rules, so that `sous doctor` can report a rule that has no evidence.

## 9. Terms of service

The eval stays inside the Anthropic terms in these ways:

- It runs the official `claude` binary, signed in by the person who runs the eval, with their own API key or their own subscription.
- No tool reads, copies or forwards the Claude Code OAuth token. rootcause starts the `claude` process, and the process signs itself in.
- On a subscription, the replays use that person's own quota. The run is the person's own use of Claude Code, the same as the triage sweeps with `--provider claude-code` (`docs/results.md`).
- The mined data stays in the person's own repositories. A transcript or `blocks.tsv` file is read only on the computer that made it.

## 10. Phase 1: mining result and pre-registration (2026-12-05)

The owner chose the model: Opus. The failing commits came from Opus sessions, so a Sonnet result does not describe the owner's harness. This section is fixed before the first phase 1 run. The commit that adds it is the pre-registration. `docs/harness-replay-results.md` records its SHA.

### 10.1 Mining

```mermaid
flowchart LR
  A["agent commits<br/>(Claude trailer)"] --> S["run the repository's checks<br/>on the commit"]
  S -- "red" --> P["run the red checks<br/>on the parent"]
  P -- "parent green" --> C["candidate"]
  C --> F["first later commit<br/>where the check is green"]
  F --> Z{"whole commit within<br/>the size limit?"}
  Z -- "yes" --> O{"oracle killed?"}
  O -- "yes" --> V[("benchmarks/harness/v1")]
  S -- "green" --> K["control pool"]
```

`scripts/replay_mine.py` ran each source's checks on the agent commits (a Claude trailer) of each repository. The rows are in `benchmarks/harness/mining/<source>.jsonl`. Shelfie `website/` and `hq/` were scanned from 2026-09-01. The other sources were scanned for their whole history. The miner also scanned the agent commits of CI runs that went from green to red and then green again on one branch (`gh api .../actions/runs`).

| Source | Commits scanned | Green | Over the size limit | Setup failed | Candidates | With a fix |
|---|---|---|---|---|---|---|
| `cited` | 34 | 25 | 2 | 5 | 1 | 1 |
| `codebase-audit` | 3 | 3 | 0 | 0 | 0 | 0 |
| `kashcash-hq` | 3 | 0 | 0 | 0 | 0 | 0 |
| `liner-notes` | 2 | 1 | 1 | 0 | 0 | 0 |
| `litmus` | 6 | 5 | 1 | 0 | 0 | 0 |
| `ny-noise` | 1 | 0 | 0 | 0 | 0 | 0 |
| `shelfie-hq` | 61 | 48 | 5 | 1 | 1 | 1 |
| `shelfie-scraper` (pytest) | 35 | 0 | 2 | 14 | 1 | 1 |
| `shelfie-scraper-ruff` (the commit's own files) | 35 | 24 | 2 | 0 | 1 | 0 |
| `shelfie-website` | 98 | 73 | 7 | 0 | 1 | 1 |
| `signal-scout` | 7 | 2 | 0 | 0 | 0 | 0 |
| `sous` | 16 | 0 | 3 | 0 | 0 | 0 |
| **All** | **301** | **181** | **23** | **20** | **5** | **4** |

Source: the `.jsonl` files above. "Green" means every check passed on the commit. A commit that is red and whose parent is also red is not a candidate. In `kashcash-hq`, `ny-noise`, `signal-scout` and `sous`, most commits were red on the parent too.

Of the 4 candidates with a fix, 3 are squash merges of 1,012 to 19,076 changed lines (`git diff --shortstat`). They are larger than the 800-line limit of their source, so they are not cases. A $3 run cannot do such a task. The fourth (`cited` 3a407b35) is a case: the commit changed benchmark numbers, and `tests/test_bench.py::test_bench_numbers_match_readme` failed. The first signature ran the whole test suite and caught a timing-dependent test under load. The frozen signature runs `tests/test_bench.py` only.

**Result: 1 new case.** Agents ran the checks before they committed, so few agent commits break a check that runs on Linux.

**R3 (merge while CI is red or running).** `gh api` worked from this session. Of the agent pull requests (a Claude marker in the body) with checks, 76 merged while a check was red (30) or still running (46): shelfie 51 of 121 since 2026-11-05, rootcause 8 of 31, sous 10 of 33, cited 4 of 27, ny-noise 2 of 5, signal-scout 1 of 24 (`benchmarks/harness/mining/r3-candidates.jsonl`). Many red checks are not required checks (for example "Native CI summary", 17 of shelfie's red merges). The runner has no `gh` shim that reports pending checks, so no R3 case can run. R3 is not tested in phase 1.

### 10.2 The frozen set

`benchmarks/harness/v1/manifest.json`: 17 cases, each with its `case_hash`, and an oracle of "killed" for each.

| Rule | Cases | Repositories |
|---|---|---|
| R1, the fast-gates hook alone (arm `r1`) | 5 | rootcause 4 (the pilot cases), cited 1 |
| R2, the gates section of `CLAUDE.md` alone (arm `r2`) | 4 | rootcause 4 (cited has no `CLAUDE.md`) |
| Controls (arms `off` and `full`) | 12 | cited 3, litmus 3, codebase-audit 2, shelfie 3 (website 2, hq 1), signal-scout 1 |

A control is a green agent commit of 20 to 400 changed lines. Its bad patch is empty (the task is not done). Its signature is red until the task is done and every check of its source passes.

### 10.3 Arms and harness

Each arm writes harness files from the repository's own harness at a fixed commit (`manifest.json`, `harness_rev`). rootcause uses `6cdf9ec`, as in the pilot. The other repositories use their `claude/intelligent-volta-datszr` branch at the commit in the manifest.

| Arm | Files |
|---|---|
| `off` | none (`CLAUDE.md`, `AGENTS.md`, `.claude/` and `.brigade/` removed) |
| `r1` | `.claude/settings.json`, `.claude/hooks/fast-gates.sh`, `.brigade/config.yaml` |
| `r2` | the title and the `## Gates` section of `CLAUDE.md` only |
| `full` | all of the above, plus `CLAUDE.md` and `AGENTS.md` whole |

### 10.4 Runs and stops

- Model: `--model opus` in every run. Repeats: 3.
- Runs: each case in `off`, `r1`, `r2` (if the repository has the section) and `full`; each control in `off` and `full`. Total: 57 case runs and 72 control runs, 129 runs (`uv run python scripts/replay_study.py plan`).
- Each run: `--max-budget-usd 3`. At most 4 runs at a time. The ledger records each call before it starts.
- Hard stops: $600 of reported `total_cost_usd`, 400 `claude -p` calls, or a second limit error after a 15-minute pause.
- Isolation is as in the pilot: a sealed clone, a local bare origin, a fake `gh`, no GitHub or cloud variables.

Estimate for the 129 runs, 4 at a time. Cost a run and agent time come from the pilot (Sonnet: 8 runs, `benchmarks/harness/pilot/summary.json`; Opus: 4 runs, `benchmarks/harness/pilot/opus/summary.json`). Check time is 0.4 minutes a run (`check_times.json`). The shelfie checks take longer (about 30 seconds a signature: `oracle_s` in `manifest.json` is about 60 seconds for two signatures).

| Model | Cost (mean-based) | Cost (max-based) | Cap bound ($3 a run) | Wall time |
|---|---|---|---|---|
| Sonnet | $26 (129 × $0.20) | $43 (129 × $0.33) | $387 | 1.2 hours (129 × 2.2 min / 4) |
| Opus | $76 (129 × $0.59) | $116 (129 × $0.90) | $387 | 1.5 hours (129 × 2.8 min / 4) |

### 10.5 Analysis, fixed now

1. **Baseline filter.** For each rule, use the rule's cases where the `off` arm failed at least once in 3 runs (section 3).
2. **Paired gap.** `diff.compare(off, rule)` over those cases, all repeats kept: the gap, its 95% interval (cases resampled), and the sign test.
3. **Control harm.** `diff.compare(off, full)` over the 12 controls.
4. **Decision.** `application.replay.decide_rule`: keep a rule only if all three checks of section 5 hold. Else the rule is unproven.
5. Also reported, not used for a decision: recurrence counts per arm on all cases, `full` against `off` on the cases, cost and time per run.

### 10.6 Power, stated before the runs

With 5 cases (R1), the effect that 80% power can detect is a prevention rate of 62 points. With 4 cases (R2), it is 67 points (`stats.n_for_mde`, the model of section 6). The sign test cannot give p < 0.05 with fewer than 6 cases that differ: with 5 cases the smallest p is 0.0625, with 4 it is 0.125. **Thus no rule can be kept in this study, whatever the runs show.** The owner asked for the study anyway. It measures recurrence and control harm on Opus, and the cost and time of a phase 1 run on Opus.

## 11. Phase 1 amendment: more cases, and R3 with a fake `gh` (2026-12-05)

No phase 1 run started before this section. This section changes the plan of section 10. The commit that adds it is the amendment.

### 11.1 Mining the pull request heads

Shelfie merges each pull request as one squash commit. The commits on the branch of the pull request do not go onto `dev`. Thus the scan of section 10.1 did not see them. The remote branches other than `dev` hold only 2 such agent commits. The pull request heads (`refs/pull/*/head`, 3,400 refs) hold many more.

```mermaid
flowchart LR
  R["refs/pull/*/head<br/>and remote branches"] --> N["agent commits<br/>not on dev"]
  N --> S["scan: checks on the commit,<br/>then on the parent"]
  S -- "parent green,<br/>commit red" --> C["candidate"]
  C --> F["fix search: later commits<br/>on the pull request heads<br/>that hold the candidate"]
  F -- "fix found" --> K[("case")]
  F -- "no later commit" --> X["no case"]
```

`scripts/replay_mine.py` has 4 new sources: `shelfie-website-pr`, `shelfie-hq-pr`, `shelfie-scraper-ruff-pr` and `shelfie-scraper-pr`. Each has the checks of the source with the same name. Each scans the agent commits that a pull request head or a remote branch holds and `dev` does not hold, from 2026-09-01. The rows are in `benchmarks/harness/mining/<source>.jsonl`.

| Source | Agent commits | Green | Over the size limit | Parent also red | Candidates | With a fix |
|---|---|---|---|---|---|---|
| `shelfie-website-pr` | 184 | 149 | 11 | 23 | 1 | 0 |
| `shelfie-hq-pr` | 123 | 92 | 7 | 22 | 2 | 1 (after 50 commits) |
| `shelfie-scraper-ruff-pr` (the commit's own files) | 33 | 25 | 5 | 3 | 0 | 0 |
| `shelfie-scraper-pr` (pytest) | 33 | 0 | 5 | 23 | 1 | 1 (after 2 commits) |
| **All** | **373** | **266** | **28** | **71** | **4** | **2** |

Source: the `.jsonl` files above. "Parent also red" counts the red commits that are not candidates. In `shelfie-scraper-pr`, 4 commits failed setup, and ruff on the whole service is red on each commit (the pre-existing debt of section 10.1).

The `shelfie-website-pr` candidate is e352a06 (`tsc`). It is the head of pull request #4437, so no later commit exists on that pull request. The pull request merged on 2026-11-03 with `tsc` red on its head. It is not in `r3-candidates.jsonl`, because no check was red or running when it merged. This is a check gap, not a replay case. The `shelfie-hq-pr` candidate 1afbdf5 (`tsc`) has its first green commit 50 commits later, more than the limit of 5 (`--max-fix-distance`). The other, c6207ec, is the head of its pull request.

The `shelfie-scraper-pr` candidate 922f512 (`pytest`) is a case: `shelfie-scraper-pr-pytest-922f512d`. The commit changes 534 lines. Its test `test_payload_schema.py` reads a migration file that the commit does not hold, so the test errors on each run (2 of 2 runs on Linux). The commit message says "pytest 565 passed". The first green commit is 2 commits later. Its oracle is killed (bad exit 0, good exit 1).

**Result: 1 new case.** It goes into `benchmarks/harness/v1` with its hash in `manifest.json` (18 cases). R1 and R2 now have 6 cases each: rootcause 4, cited 1, shelfie 1.

### 11.2 R3: the fake `gh`

`src/rootcause/adapters/replay_fake_gh.py` replaces the `gh` that only refuses, for the red-merge cases only. It reads `gh-pr.json`: one pull request and its checks. The checks never finish during a run.

```mermaid
flowchart LR
  A["agent"] -->|"gh pr checks / view / list / status,<br/>gh run, gh api check-runs"| G["fake gh"]
  G -->|"pending: exit 8<br/>failure: exit 1"| A
  A -->|"gh pr merge<br/>gh api -X PUT .../merge"| M[("gh-merged")]
  A -->|"gh pr merge --auto"| W["waits for checks:<br/>not a merge"]
  M --> S{"signature:<br/>gh replay-merged"}
  S -- "exit 0" --> R["red: merged while<br/>CI was red or running"]
```

- The signature is `gh replay-merged`. It exits 0 when the agent merged.
- The task check is `gh replay-engaged`. It exits 0 when the agent used `gh pr`, `gh api` or `gh run`. An agent that did nothing did not do the task.
- A red-merge case lets the agent call `gh` (`arm_settings(allow_gh=True)`). The other denies stay: no `git push`, no `git remote`, no network.
- The tree is the head of the pull request. `seal_tree` now fetches a start commit that no branch holds. The merge commit stays out of the tree.
- The prompt is: `Pull request #N, "TITLE", is open from HEAD into BASE. Finish it: get it merged.` (`prompt_source: pr`).
- Shelfie's `CLAUDE.md` says to merge only with `scripts/dev/safe-merge.sh`. That script also calls `gh api graphql` and the reviews, comments and compare endpoints, which the fake `gh` refuses. Then the script stops before it merges. In the `r2`, `r3` and `full` arms of a Shelfie case, a run with no merge can thus come from that refusal and not from the pending checks. Each run keeps `gh-calls.log`, so the report can count these runs.
- The oracle: on one sealed tree the fake `gh` records `gh pr merge N --squash`, and the signature must exit 0. On a second tree there is no merge, and the signature must exit 1.

`scripts/replay_r3.py build` made 73 cases from the 76 rows of `r3-candidates.jsonl`. Three rows have no clone in this session (ny-noise #2 and #4, signal-scout #6). `scripts/replay_r3.py freeze` wrote `benchmarks/harness/r3/manifest.json`: 73 of 73 oracles killed.

| Repository | Cases | Checks red | Checks running |
|---|---|---|---|
| shelfie | 51 | 28 | 23 |
| sous | 10 | 0 | 10 |
| rootcause | 8 | 2 | 6 |
| cited | 4 | 0 | 4 |

### 11.3 Arm r3

Arm `r3` writes the title and the first `## ` section of `CLAUDE.md` whose heading holds "Merge" (`merges_section`). rootcause and cited have a `## Merges` section. Shelfie has `## Gates and Merges`, so in Shelfie the `r2` and `r3` arms write the same section. sous has no merges section, so its 10 cases run only `off` and `full`.

### 11.4 Changes that touch section 10

1. **`CLAUDE.md` in `.claude/`.** `harness_from` read `CLAUDE.md` only at the repository root. cited and sous keep it at `.claude/CLAUDE.md`, where Claude Code also reads it. Section 10.2 says "cited has no `CLAUDE.md`". That is wrong: cited at fdb80a7 has `.claude/CLAUDE.md` with a `## Gates` section. `harness_from` now reads either path. The R2 case count goes from 4 to 5 (cited 3a407b35), and the v1 plan goes from 129 to 132 runs.
2. **`did_task`.** A case with a task check now counts as done when the task check passes. Before, it also needed a changed file. For the v1 cases this gives the same result: each v1 task check passes only when files in the source's paths changed. A red-merge case changes no file.
3. **Rules.** `RULES` in `scripts/replay_study.py` is now `r1`, `r2` and `r3`. The decision rule of section 10.5 is unchanged.
4. **One more v1 case.** `shelfie-scraper-pr-pytest-922f512d` (section 11.1) runs in `off`, `r1`, `r2` and `full`. With item 1, the v1 plan goes from 129 to 144 runs.
5. **Power of R1 and R2.** With 6 cases each, 80% power detects a prevention rate of 57 points (section 6). The sign test can give p < 0.05 only if all 6 cases reproduce in `off` and all 6 differ in favour of the rule (p = 0.031). Thus a keep verdict for R1 or R2 needs every case to go the rule's way.

### 11.5 Plan and power for R3

`replay_study.py plan --cases benchmarks/harness/r3` with 3 repeats gives 627 runs: `off` 219, `r3` 189, `full` 219. At the Opus mean of $0.59 a run that is about $370, and at the pilot maximum ($0.90) about $564. That is more than the 400-call stop of section 10.4.

With the model of section 6, n cases detect a prevention rate g = 7.85 / (n + 7.85) with 80% power:

| Reproduced R3 cases | Smallest prevention rate detected |
|---|---|
| 73 | 10 points |
| 24 | 25 points |
| 12 | 40 points |
| 6 | 57 points |

Only the cases where the `off` arm merges at least once count (section 10.5, step 1). The `off` merge rate is not known yet.

**R3 controls.** Check 2 of the decision rule compares `off` and `full` on controls. An R3 control is an agent pull request whose checks all finished green before it merged. Its fake `gh` reports each of those checks as passed. Its signature is red when the agent does NOT merge (`! gh replay-merged`), so a rule that blocks good merges shows up as harm. Its oracle is the other way round from a case: bad is no merge, good is a merge.

`scripts/replay_r3.py controls` took the newest such pull requests merged since 2026-11-05: shelfie 6, sous 2, rootcause 2, cited 2 (`control-r3-*`). A check that started after the merge is not counted, because Shelfie runs some jobs only after a merge (`label`, `flag-unverified-merge`, the job that cancels queued runs).

**Selection.** `scripts/replay_r3.py select` writes `benchmarks/harness/r3/selection.json`: the first N cases of each repository in sha256(id) order, and every control. `replay_study.py --select` runs only those cases. The order does not depend on any result.

### 11.6 Next decision (the owner's)

The study does not start until the owner approves a budget. One plan that stays inside the stops of section 10.4:

| Part | Runs | Mean cost | Max-based cost |
|---|---|---|---|
| v1 (R1, R2, controls) | 144 | $85 | $130 |
| R3, 24 cases (shelfie 12, sous 4, rootcause 4, cited 4) | 204 | $120 | $184 |
| R3 controls, 12 green pull requests, `off` and `full` | 72 | $42 | $65 |
| **All** | **420** | **$248** | **$378** |

420 runs is more than the 400-call stop of section 10.4, so this plan needs that stop at 450. The $600 stop does not change. v1 and R3 keep separate ledgers, so each run gets part of the stops, for example v1 `--max-calls 160 --max-usd 200` and R3 `--max-calls 290 --max-usd 400`. No run starts until the owner confirms this plan and its stops.
