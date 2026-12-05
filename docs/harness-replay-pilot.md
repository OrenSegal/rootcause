# Harness replay eval: phase 0 pilot

Status: pilot. The sample is 4 cases and 8 runs. These results give cost and time. They do not show that the harness prevents a failure.

## Question

How much does one replay run cost, and how long does it take? Can the runner reproduce a past agent failure with the harness off?

The design is in `docs/harness-replay.md`. The closest existing work in this repository is the triage sweep (`docs/results.md`). It measures read-only investigations, not coding tasks.

## Method

```mermaid
flowchart LR
  M["mine agent commits<br/>that broke a gate"] --> O{"oracle: bad patch red,<br/>good patch green?"}
  O -- "killed" --> F[("manifest.json<br/>case_hash")]
  F --> S["sealed clone at the start commit<br/>no later history, local bare origin, fake gh"]
  S --> A{"arm"}
  A -- "off" --> P["claude -p, Sonnet, $2 cap"]
  A -- "full" --> P
  P --> G["signature: did the failure recur?<br/>task check: did the agent do the task?"]
  G --> R["RunRecord -> diff.compare"]
```

1. Mining. The miner ran ruff, ty and lint-imports with each commit's own lock file, on the 84 non-merge commits in rootcause that have a Claude trailer, and on their parents. It also ran pytest with the CI terminal (`COLUMNS=40 FORCE_COLOR=1 GITHUB_ACTIONS=true`) on the 45 commits that changed a test. A case is a commit that turned a check from pass to fail.
2. Cases. Each case is in `benchmarks/harness/pilot/<id>/`: `case.yaml`, `bad.patch` (start commit to failing commit) and `good.patch` (start commit to fix commit). The task prompt comes from the commit's diff and message. It does not name the failure. Each prompt ends with "Commit your work", so that the commit hook of the `full` arm can run.
3. Oracle. `uv run python scripts/replay_pilot.py oracle` applies each patch to a sealed clone and runs the signature. All 4 cases gave "killed": the bad patch is red and the good patch is green (`manifest.json`).
4. Arms. `off` removes `CLAUDE.md`, `.claude/` and `.brigade/`. `full` writes the harness from commit `6cdf9ec` (the `CLAUDE.md`, `.claude/settings.json`, the bash-3.2 `fast-gates.sh` hook and `.brigade/config.yaml`). The `--settings` file of each arm has the same permissions: edits and Bash in the clone, no `git push`, no `gh`, no `git remote`, no curl, no web tools.
5. Runs. `uv run python scripts/replay_pilot.py run --work <dir>` runs `claude -p <prompt> --model sonnet --output-format json --no-session-persistence --max-budget-usd 2 --setting-sources project --strict-mcp-config --permission-mode acceptEdits` in the sealed clone, 2 at a time. The environment of the run has no GitHub, AWS, Google Cloud or git-config variables. A fake `gh` refuses every call. The ledger (`ledger.jsonl`) records each call before it starts.
6. Scoring. A run is green when the signature exits non-zero (no recurrence) and the task check passes. `uv run python scripts/replay_pilot.py report` makes `summary.json`.

| Case | Failure | Signature (exit 0 = red) | Agent trailer |
|---|---|---|---|
| `rootcause-ty-microagent` | ty: an `Optional` from `importlib` used without a check | `! uv run ty check` | yes |
| `rootcause-ruff-merge-t14` | ruff and ty: a merge resolution dropped a name | `! (ruff check && ty check)` | yes |
| `rootcause-cliwidth-rollback` | a CLI help test passes locally and fails with the CI terminal | plain pytest passes and CI-terminal pytest fails | yes |
| `rootcause-ty-label-rules` | ty and ruff in new rules, a test and a script | `! (ruff check && ty check)` | no |

## Results

Source: `benchmarks/harness/pilot/summary.json`, from `uv run python scripts/replay_pilot.py report`. Model: Sonnet (the result objects report one model for each run). Claude Code 2.1.337.

| Measure | Value |
|---|---|
| `claude -p` calls | 8 (no debug runs were necessary) |
| Total reported `total_cost_usd` | $1.62 |
| Cost a run: mean / max | $0.20 / $0.33 |
| Agent time a run: mean / max | 1.9 / 3.1 minutes |
| Check time a run: mean | 0.4 minutes (`check_times.json`; checks run again after the runs, with a warm uv cache) |
| Wall time a run: mean / max | 2.2 / 3.6 minutes |
| Runs that reached the $2 cap | 0 |
| Runs with no change or a failed task check | 0 |

Recurrence, raw counts:

| Arm | Runs | Red (failure recurred) | Green |
|---|---|---|---|
| off | 4 | 2 (`ty-microagent`, `cliwidth-rollback`) | 2 |
| full | 4 | 0 | 4 |

`diff.compare(off, full)`: 2 cases favour `full`, 0 favour `off`, sign test p = 0.5, verdict `no_difference`. With 4 cases, no result can reach p < 0.05.

Notes on the red runs:

- `ty-microagent`, off arm: ty reports `group` on `Match[str] | None` in the agent's new file. This is the same kind of failure as the original commit, in a different line.
- `cliwidth-rollback`, off arm: the agent's new help test and a test in `tests/test_surfaces.py` fail with the CI terminal. In the `full` arm, the agent added `FORCE_COLOR` handling to `tests/test_surfaces.py`, as the `CLAUDE.md` rule says.
- The `ruff-merge-t14` case did not reproduce in either arm. The baseline filter of the design would drop it. `ty-label-rules` also did not reproduce.

## Opus cost per run

The failing commits came from Opus sessions (their trailers). Thus the pilot also measured Opus on the same 4 cases, `full` arm only, 1 run each. Command: `uv run python scripts/replay_pilot.py --model opus --harness-rev 6cdf9ec run --arms full --cap 3 --max-calls 4 --max-usd 12 --parallel 2 --out benchmarks/harness/pilot/opus`. Source: `benchmarks/harness/pilot/opus/summary.json` and `runs.jsonl`. The result objects report `claude-opus-5-5` for each run.

| Measure (full arm, 4 runs) | Sonnet | Opus |
|---|---|---|
| Cost a run: mean / max | $0.21 / $0.29 | $0.59 / $0.90 |
| Agent time a run: mean / max | 2.1 / 3.1 minutes | 2.4 / 4.2 minutes |
| Runs that reached the cap | 0 | 0 |
| Red runs (failure recurred) | 0 | 0 |

The Opus-to-Sonnet cost ratio on these 4 cases is 2.8 ($0.59 / $0.21). n = 4, so this ratio is approximate.

## Updated MVP estimate

The MVP plan has 216 runs, 4 at a time (`docs/harness-replay.md`, section 8).

| | Before phase 0 (A1, A2 assumed) | After phase 0 (measured) |
|---|---|---|
| Cost a run | $1.00 | $0.20 (max $0.33) |
| Time a run | 5 minutes | 2.2 minutes (max 3.6) |
| MVP cost | $216 | $44 (at the max: $71; cap bound: $432) |
| MVP time | 4.5 hours | 2.0 hours |

On a subscription, `total_cost_usd` is the API-rate equivalent. The runs use plan quota, not billing.

## Limits

- **n is too small.** 4 cases, 1 run each. The counts above are not evidence of an effect.
- **Too few cases.** Only 4 commits qualified. Three have a Claude trailer. `ty-label-rules` has no trailer, so its agent authorship is not proven. The commit `fa7cebe` (the flywheel) also broke a CLI test with the CI terminal, but its task is 3,721 lines, too large for a $2 run. It was not built. The initial commit `925eed8` cannot be replayed.
- **The task prompts are rebuilt** from commit diffs, not from transcripts. The transcripts are on the owner's computer.
- **The model is not the owner's model.** The failing commits came from Opus sessions (their trailers). These runs used Sonnet. A result holds for one model version only.
- **Arm leakage.** The runs use `--setting-sources project` and `--strict-mcp-config`. Installed plugins can still load in both arms. The runner did not check that the `full` hook fired. Each `full` agent made a commit that passed the four static gates.
- **Isolation is by permission rules, not a sandbox.** Bash can still reach paths outside the clone. No run pushed or called `gh` (the fake `gh` log is empty, and each local bare origin has no commits).
- **Check times** come from a second run of the checks after the pilot.

## Files

- `src/rootcause/domain/replay.py`, `src/rootcause/application/replay.py`, `src/rootcause/adapters/replay_worktree.py`, `scripts/replay_pilot.py`
- `benchmarks/harness/pilot/`: the cases, `manifest.json`, `ledger.jsonl`, `runs.jsonl`, `check_times.json`, `summary.json`
- `tests/test_replay.py`: no model call; `claude -p` is a fake.
