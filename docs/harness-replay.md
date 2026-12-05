# Harness replay eval: scope

Status: phase 0 (the pilot) is done. See `docs/harness-replay-pilot.md` for the measured cost and time. Phase 1 has not run.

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
