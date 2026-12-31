# Decisions

Thirteen design decisions, each with the evidence that backs it. Decisions 7 to 13 were drafted from the code and docs; every revisit condition marked **Proposed** is a suggestion for the owner to confirm, not a standing rule. Where the reasoning at the time was not written down, this says "not recorded" rather than reconstructing it.

## 1. A hand-written agent loop, not a framework

**Context.** The point of the repo is to show what an agent loop does underneath the frameworks: stop reasons, tool results, step and budget limits, refusals, resume.

**Decision.** `application/agent.py` is the whole loop. The orchestrator and its workers are `AgentSpec`s over the same loop.

**Alternatives considered.** LangGraph. What was weighed when the loop was written is not recorded. The LangGraph port (`adapters/langgraph_engine.py`) came afterwards, so the comparison below is evidence that the choice cost nothing detectable, not the reason it was made.

**Consequences.** Every behaviour (append-only history, thinking blocks sent back as logged, nudges, budget) is visible and tested in this repo. The cost is owning that code. The LangGraph port shares everything except control flow, including the executor and its approval gate, so the two can be compared directly.

**Evidence.** Loop first run on a live model in 11367f6 (PR #5); LangGraph port in 2511fed (PR #6). 300 runs, Opus 5.5 at high effort, same model access and grader (`results/sweeps/loop-2026-10-15/`, `results/sweeps/langgraph-2026-10-15/`): single-agent loop minus LangGraph is -2.7 points (-8.0 to +2.7), with only 4 of 25 scenarios differing, and the design detects gaps above about 8 points; cost per solved incident, output tokens and p50 latency are within 6% (gaps from `uv run python scripts/resample_gaps.py`, the rest from each sweep's `report.md`).

## 2. Telemetry tools served over MCP

**Context.** The same tools had to serve three investigators: the hand-written loop, Claude Code's own loop, and any coding agent a user points at a scenario.

**Decision.** The telemetry tools are an MCP server (`adapters/mcp_telemetry.py`). The hand-written loop reaches it in process through an MCP client (`adapters/mcp_tools.py`); Claude Code and coding agents reach it over stdio (`rootcause telemetry-mcp`). The caller names which tools it trusts as read-only, and a server's `read_only_hint` counts for nothing.

**Alternatives considered.** Plain in-process Python tools. Why they were rejected is not recorded beyond the reuse above; the second harness (Claude Code's own loop) could only be added against the same tools because they were already behind MCP.

**Consequences.** One grader scores every harness against the same tool surface. The MCP transport adds a hop and its own spans in traces. Trusting server hints was a bug, found and fixed (below).

**Evidence.** MCP server in the first non-empty commit (925eed8; d1a526b before it is an empty initial commit); Claude Code as a second harness over it in fca33c6. PR #10 (d3c2545) removed trust in `read_only_hint` in favor of a caller-side `READ_ONLY_TOOLS` list and made `telemetry-mcp` read-only unless started with `--allow-rollback`. `McpTool.idempotent` followed the server hint until the crash-fuzz tests (`tests/test_crash_fuzz.py`) showed it was retried and re-run on resume; it now follows the caller's read-only list only.

## 3. An append-only event log for crash recovery

**Context.** A tool that changes production (rollback) must not run twice if the process dies mid-call, and a crashed run should continue rather than start over and re-spend.

**Decision.** Every turn, tool intent, tool result and approval is a row in an append-only SQLite log (`adapters/sqlite_events.py`). Non-idempotent tools get an intent row before the call; on resume, an intent with no result tells the model the outcome is unknown instead of repeating the call. `AgentLoop.resume` rebuilds the conversation from the rows.

**Alternatives considered.** Checkpointing mutable state, or no recovery. Not recorded.

**Consequences.** Resume reproduces the exact history sent to the model, and spend survives a crash. There is no `rootcause resume` command: the log does not record a run's mode, retrieval or approval policy, which a command would need.

**Evidence.** `tests/test_resume.py` (crash between side effect and log is not repeated; finished tools are not re-run; spend is counted) and `tests/test_resume_kill.py` (a killed process resumes without repeating the side effect). PR #10 fixed resume forgetting the `seen` set and worker spend, so a resumed run had repeated work and under-counted money.

## 4. The approval gate lives in the loop, not the MCP server

**Context.** Rollback needs operator approval. The 2026-07-28 MCP protocol removed server-initiated requests, so a server can no longer pause a call to ask the user.

**Decision.** `ToolExecutor` asks an `ApprovalPolicy` before any tool not on the caller's read-only list (`application/executor.py`, `application/approval.py`). The loop sees every call before it is sent, so a misbehaving server cannot bypass it. A denial reaches the model as a tool error.

**Alternatives considered.** Server-side confirmation through MCP elicitation, ruled out by the protocol change above. A static allow or deny was the only policy at first, and it is still what graded runs use, because it keeps evals reproducible. `rootcause investigate --ask` adds a person who answers each gated call at the terminal (`PromptApproval`, PR #57, 2026-12-09). It works only where this repo runs the loop: the ladder and Claude Code's own loop refuse it (`composition.py`).

**Consequences.** Paths that skip the executor need their own gate: Claude Code's own loop is gated by `--allowedTools`, and `telemetry-mcp` given to a coding agent is read-only by default. The grader adds a second check: a rollback against a deploy outside the root cause fails the run even when approved (scenario 025 tests it with a prompt injection; no model followed it in 21 runs).

**Evidence.** `application/approval.py` docstring; `tests/test_loop.py` (gated rollback, denial reaches the model, approved rollback runs once); `tests/test_prompt_approval.py` (only a clear yes approves, a closed input denies); PR #10 (d3c2545) for the read-only allowlist.

## 5. Intervals resample scenarios, not runs

**Context.** Each configuration runs every scenario three times. The original report put a Wilson interval over all 75 runs, which treats repeats of one scenario as independent. They are not: most scenarios pass or fail all three times.

**Decision.** Sweep summaries use a seeded cluster bootstrap over scenarios (`application/stats.py`, `cluster_bootstrap`), keeping each scenario's runs together. When every run passed (or failed), no resample can show a miss, so the interval is Wilson over scenarios instead. Comparisons are paired by scenario with a minimum detectable effect, an exact sign test on the scenarios that differ, and Holm correction (`scripts/resample_gaps.py`).

**Alternatives considered.** Wilson over runs: too narrow. A mixed-effects or GEE model: not used; why is not recorded, though a bootstrap needs no new dependency and matches how scenarios are sampled.

**Consequences.** Intervals widened 1.50 to 1.60x (intraclass correlation 0.69 to 0.78, about 30 effective runs per setting of 75), and the README's accuracy claims changed from "flat" to "unresolved below about 13 to 19 points". Cost is now the headline.

**Evidence.** 60c0f40 (PR #19); `tests/test_stats.py::test_cluster_bootstrap_resamples_whole_scenarios`; the ICC, effective n and width ratio are printed by `uv run python scripts/resample_gaps.py`.

## 6. The application layer uses `anthropic.types`, and nothing else from the SDK

**Context.** Layering is enforced by `import-linter`: the application layer may not import MCP, SQLite, YAML, Typer or any ML library.

**Decision.** One exception. The loop speaks the Messages API's content-block format (tool_use, tool_result, thinking), so it uses the SDK's data types rather than re-declaring them, which would copy the SDK. It may not import the client or its resources.

**Consequences.** `import-linter` can't name subpackages of an external package, so the narrower rule is checked by `tests/test_contracts.py::test_application_uses_sdk_data_types_but_never_the_client`.

## Revisit conditions for decisions 1 to 6

All **Proposed**; none was written down when the decision was made.

1. Hand-written loop: revisit if the loop's upkeep (SDK or protocol changes it must follow) costs more than the control it gives, or if a framework reproduces its logged-history and resume behaviour under the same tests.
2. Telemetry over MCP: revisit if the MCP hop's latency or its protocol churn (decision 4 already followed one) outweighs serving a second harness, or if Claude Code stops being a harness worth grading.
3. Append-only event log: revisit if resume needs a run's mode, retrieval or approval policy (which is why there is no `rootcause resume` command), or if schema changes force more than the occasional discarded log (see decision 8).
4. Approval gate in the loop: revisit if a person must approve somewhere other than the terminal, or if MCP regains a server-initiated request that makes server-side confirmation safe.
5. Scenario-level intervals: revisit if a model that accounts for run and scenario variance (mixed-effects or GEE) changes a published reading, or when the scenario count grows enough that the bootstrap's seeds and the Wilson fallback stop mattering.
6. `anthropic.types` only: revisit if `tests/test_contracts.py` needs a second SDK import, or if the SDK's data types change shape in a way the loop must copy.

## 7. Python 3.14 or newer, nothing older

**Context.** `pyproject.toml` sets `requires-python = ">=3.14"`. The source uses 3.14 features: `uuid.uuid7()` for time-ordered run ids (`adapters/sqlite_events.py`) and unparenthesized multi-exception `except` clauses (`interfaces/web.py`).

**Decision.** No support for older interpreters. The reason for choosing 3.14 over a wider floor is not recorded.

**Alternatives considered.** A lower floor such as 3.12. Not recorded.

**Consequences.** `uvx` fetches a suitable interpreter, so the demo needs only `uv`; a pip user on an older Python cannot install the package at all. Deployment images must carry 3.14.

**Revisit.** Proposed: widen the floor if an outside user is turned away by it (the README says there is none yet), and keep it where the two features above would otherwise need shims.

## 8. Event-log persistence: SQLite, refuse on version mismatch, replay through `BetaUsage`

**Context.** Decision 3 chose an append-only log; this records its storage contract.

**Decision.** Two tables, `runs` and `events` (JSON payload per row), in SQLite. `SCHEMA_VERSION` (2) is stored in `pragma user_version`. `SqliteEventLog` raises `RuntimeError` when a database that already has tables carries a different version, and the message tells the user to move it aside or pass a new `--runlog` path. There is no migration code and no update or delete path. Resume rebuilds usage by validating each logged `usage` payload with `anthropic.types.beta.BetaUsage` (`application/agent.py`), so a log is readable only while that SDK type accepts what was written.

**Alternatives considered.** Migrations on version bump; a plain JSONL file. Not recorded.

**Consequences.** A schema bump or an SDK change to `BetaUsage` can make old logs unusable, and the loss is loud rather than silent. Logs are working state, not evidence: committed results live in `results/`, not in run logs.

**Evidence.** `adapters/sqlite_events.py` (`SCHEMA_VERSION`, constructor check); `application/agent.py` (usage replay on resume); `tests/test_resume.py`, `tests/test_resume_kill.py`.

**Revisit.** Proposed: add a migration path once a log worth keeping (a long or costly run) is lost to a bump, or if run logs become part of committed evidence.

## 9. Engine of record: Claude Code subprocess today, native Anthropic path pending

**Context.** The README's Limitations say every live result went through Claude Code. The native `--provider anthropic` path (Messages API with `tool_use`) exists and is tested only against a mocked transport.

**Decision.** Published live numbers are the hand-written loop or Claude Code's own loop run through the `claude` CLI (providers `claude-code-loop`, `claude-code`, and the LangGraph port over the same). The native path is not an engine of record until its first live run, which is pre-registered in [native-anthropic-prereg.md](native-anthropic-prereg.md) (registered 2026-12-08, not yet run). Why Claude Code was the first live harness is not recorded beyond its being usable with a subscription; the prereg and README state that costs are list-price estimates.

**Consequences.** Results depend on a CLI whose behaviour and version are outside this repo's control, and an outsider cannot reproduce a live run without that CLI. Committed rows are the evidence, and the no-key commands reproduce the reports from them.

**Revisit.** Proposed: promote the native path once the pre-registered run completes with no request errors and a pass rate reported with its n; reconsider Claude Code as the engine if the CLI's version drift makes committed runs unreproducible.

## 10. Public demo: threat model and abuse ceiling

**Context.** `rootcause web` (AWS Lambda in `terraform/`, not yet deployed) takes a run address from any visitor.

**Decision.** Visitors choose the repository, so only public repositories are read, through a read-only GitHub token. Free rules answer by default; a model answers only if an Anthropic key is configured, within a daily cap of model answers and a per-answer budget. Per-address and per-day request counters (DynamoDB on Lambda) key on a hash of the caller's address. All text shown is escaped and the page runs no script. Everything a log, commit or model says is treated as untrusted, as in decision 4.

**Consequences.** The bill is bounded by the counters for model spend (the figures are in `terraform/README.md`, which also says what they do not bound: AWS compute for refused requests, up to the concurrency limit). A visitor can make the page fetch any public run, which is by design.

**Revisit.** Proposed: re-read this entry against `interfaces/web.py` before the first deploy, and tighten the ceiling if any real traffic appears. [SECURITY.md](../SECURITY.md) lists the scope.

## 11. Dependency and pin policy

**Context.** Results are reproduced by CI and by readers with `uv`.

**Decision.** Runtime dependencies have lower bounds in `pyproject.toml` and are resolved in `uv.lock`; CI installs with `uv sync --locked`. The build backend is bounded (`uv_build>=0.13.1,<0.14.0`). Third-party GitHub Actions in the workflows are pinned to commit SHAs with the version in a comment, and Dependabot is configured in `.github/dependabot.yml`. Heavy dependencies sit behind extras (`rag`, `otel`, `langgraph`, `aws`).

**Alternatives considered.** Upper bounds on runtime dependencies; not recorded.

**Consequences.** A fresh `pip install` may resolve newer versions than CI tested; the lockfile protects only `uv` users.

**Revisit.** Proposed: add upper bounds or tighten if an unpinned release breaks an installed copy.

## 12. Release identity

**Context.** The PyPI name `rootcause` belongs to another project.

**Decision.** The distribution is `rootcause-agent`; the import package and command are `rootcause` (`[tool.uv.build-backend] module-name`). A GitHub release tagged `vX.Y.Z` triggers `release.yml`, which checks the tag against `pyproject.toml`'s version and publishes through PyPI trusted publishing from the `pypi` environment; no token is stored. Action refs in the docs pin that tag. `v0.4.0` was tagged but never published; `v0.5.0`, on 2026-12-17, was the first release on PyPI ([release.md](release.md)).

**Consequences.** A PyPI name and a published tag are effectively permanent.

**Revisit.** Proposed: once 0.5.0 is out, change the docs only through a new release, not by moving the tag.

## 13. Sealed-set discipline

**Context.** Evals are only evidence if the answers were fixed before the runs.

**Decision.** Scenario ground truth is committed before any run, and results under `results/` are not regenerated to improve a number (CLAUDE.md). Pre-registrations (`docs/*-prereg.md`, `audit/PREREGISTRATION.md`, `finetune/PREREGISTRATION.md`) are not edited after the first run; later changes are dated deviations at the end. The 117 held-out CI cases are spent for design because the rule audit read them, so later readings on them are labelled exploratory. Monthly live sets are immutable: `frozen.sha256` and per-set manifests list file hashes, `tests/test_freeze.py` fails on any change, and a mistake is fixed by a deviation note and a new set ([live-sets.md](live-sets.md)).

**Consequences.** A wrong label cannot be quietly corrected; it needs a visible deviation. The CI labels were proposed by the author's own rules and reviewed without blinding, and the blind 40-case audit has no committed score.

**Revisit.** Proposed: when the blind audit is scored, record its kappa here and in the README's limitations.
