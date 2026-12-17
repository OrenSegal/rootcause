# rootcause audit inventory (2026-12-17)

Read-only survey. Paths and one-line notes. Source of truth for rules: /home/user/rootcause/CLAUDE.md.
Git-tracked file counts: src 85, tests 70, scripts 16, docs 31, sweeps 48, results 133, scenarios* 294, benchmarks 1516.

## 1. Surfaces and entry points

- CLI: `rootcause = rootcause.interfaces.cli:app` (pyproject `[project.scripts]`); src/rootcause/interfaces/cli.py, 1013 lines, ~25 Typer commands (eval, report, sweep, telemetry-http, triage, monitor, loop, freeze, ...).
- MCP server (stdio/HTTP, serves scenario telemetry read-only): src/rootcause/interfaces/mcp_server.py; `telemetry-http` CLI command serves /scenarios/<dir>/mcp + /healthz.
- Web triage app (Starlette; /, /example, /triage, /health): src/rootcause/interfaces/web.py; settings and quota wired in composition.py (~L738-744).
- GitHub Actions (composite): /home/user/rootcause/action.yml (root), triage/action.yml, diff/action.yml, marketplace/triage-action/action.yml (+README).
- Other manifests for agent hosts: gemini-extension.json, llms-install.md.
- AWS Lambda deploy of web app: terraform/ (main.tf, variables.tf, outputs.tf, versions.tf, lambda.Dockerfile).
- Telemetry container: Dockerfile (python:3.14-slim, uv 0.13.1, runs `rootcause telemetry-http`, user nobody, scenarios chmod a-w).
- Standalone: micro/microagent.py (+README) - tiny separate agent; not part of package.
- Offline scripts (not shipped): scripts/*.py (16), finetune/*.py|sh (own GPU env).
- Library entry: src/rootcause/composition.py (1857 lines, the single wiring module; largest file).

## 2. Directory map (src/rootcause, 12.3k lines py total)

Layering enforced by import-linter (pyproject `[tool.importlinter]`): interfaces -> composition -> adapters -> application -> domain.

### domain (6 files, pure; no anthropic/mcp/sqlite/yaml/typer/numpy/etc)
- src/rootcause/domain/__init__.py
- answers.py - answer/verdict models
- postmortems.py - postmortem corpus models
- scenario.py - scenario schema (106 lines)
- store.py - store protocol/types (121 lines)
- telemetry.py - telemetry types (70 lines)

### application (30 files; depends on ports, not transports)
- ports.py (117) - the port interfaces adapters implement
- agent.py (355), orchestrator.py (177), investigator.py, executor.py (214; tool retry/intent rows), approval.py, budget.py, tracing.py, transcript.py, terminal.py - agent loop and runtime
- evals.py (337), sweep.py (380), stats.py, conformal.py, mutation.py, canary.py, lints.py, retrieval_eval.py, rca_benchmarks.py, ladder.py - eval harness / statistics
- triage.py (256), ci_brief.py, ci_prompt.py, diff.py (208), freeze.py, loop.py (306), live.py (225), monitor.py (431) - CI triage, monthly freeze/loop gate, monitor
- dashboard.py (690) - report/dashboard rendering
- __init__.py

### adapters (21 files; IO and vendors)
- anthropic_provider.py (73), openai_compat.py (157), claude_code.py (385), claude_code_completion.py (197), langgraph_engine.py (290), heuristic.py, rules.py - model providers and engines
- github_actions.py (611), monitor_github.py, monitor_ledger.py - GitHub CI logs, monitor
- sqlite_events.py (108) - event log
- mcp_telemetry.py, mcp_tools.py, fixtures.py, otel.py, scenario_builder.py, rca_benchmarks.py (433), corpus.py, retrieval.py - telemetry/data sources
- aws.py (71) - DynamoDB quota + SSM secrets
- __init__.py

### interfaces (4 files)
- cli.py, mcp_server.py, web.py, __init__.py

### composition
- src/rootcause/composition.py - everything is wired here; interfaces import it, not adapters

### bundled data
- src/rootcause/demo/ (21 files): 005-inventory-bad-deploy, ci-beets-39011669390, ci-dask-43458367591, ci-ipykernel-40696432425 fixtures + recorded.json; src/rootcause/py.typed

## 3. Data stores and schema

- SQLite event log: src/rootcause/adapters/sqlite_events.py; inline SCHEMA string, `pragma user_version` = SCHEMA_VERSION, refuses mismatched file, tables incl. runs and events (run_id, seq, kind, payload); read-only opener at ~L98. Path via `--runlog`.
- DynamoDB quota table (env ROOTCAUSE_QUOTA_TABLE): src/rootcause/adapters/aws.py; MemoryQuota fallback; table defined in terraform/main.tf.
- File stores (JSON/JSONL/YAML/gz): scenario dirs (deploys.json, logs.jsonl[.gz], metrics.json, traces.json, scenario.yaml), sweep dirs under results/sweeps, monitor-backfill/ledger.jsonl, tests/fixtures/ledger-2026-12-09.jsonl, benchmarks/ci/{labels,verdicts,excluded}.csv.
- No ORM, no migrations directory.

## 4. External vendors / APIs and call sites

- Anthropic API (native tool_use, not yet run live per README): src/rootcause/adapters/anthropic_provider.py; key ANTHROPIC_API_KEY (composition.py ~L738).
- Claude Code CLI (subprocess; all live results went through it): src/rootcause/adapters/claude_code.py, claude_code_completion.py; spawns with os.environ + SPAWN_ENV.
- OpenAI-compatible endpoint (open-weight/serve): src/rootcause/adapters/openai_compat.py; env base URL, key, max tokens.
- GitHub via `gh` CLI subprocess (`gh run view --log-failed`): src/rootcause/adapters/github_actions.py (L89), monitor_github.py; GH_TOKEN.
- AWS: boto3 dynamodb + ssm (aws extra): src/rootcause/adapters/aws.py; Lambda via terraform/.
- OpenTelemetry OTLP/HTTP export (otel extra): src/rootcause/adapters/otel.py; also application/tracing.py.
- LangGraph (extra): src/rootcause/adapters/langgraph_engine.py.
- fastembed / model2vec embeddings (rag extra): src/rootcause/adapters/retrieval.py.
- MCP SDK (`mcp`): adapters/mcp_telemetry.py, mcp_tools.py, interfaces/mcp_server.py.
- External benchmark datasets (OpenRCA, RCAEval): adapters/rca_benchmarks.py; test fixtures tests/fixtures/openrca, rcaeval.
- Secrets: composition.py `load_secrets(("GH_TOKEN","ANTHROPIC_API_KEY"))` reads SSM `<NAME>_PARAM`; GITHUB_SHA, GITHUB_STEP_SUMMARY read in composition.py/cli.py.
- Scripts calling vendors/GitHub: scripts/mine_ci.py, scripts/cost_breakdown.py, scripts/resample_gaps.py (subprocess/API).

## 5. Dependency manifests and locks

- pyproject.toml - name rootcause-agent 0.5.0, python >=3.14, build backend uv_build; deps anthropic, mcp, pydantic(+settings), pyyaml, structlog, typer; extras rag, otel, langgraph, aws; dev group import-linter, pytest, pytest-asyncio, ruff, ty.
- uv.lock - committed; CI uses `uv sync --locked`.
- .python-version
- finetune/requirements.in, finetune/requirements.txt - separate GPU env (ty excludes finetune/).
- terraform/.terraform.lock.hcl, terraform/versions.tf
- Docker: Dockerfile (uv 0.13.1 pinned), terraform/lambda.Dockerfile, .dockerignore (excludes results, scenarios/*/raw)
- .github/dependabot.yml - github-actions ecosystem only, weekly (no pip/uv, no docker, no terraform).
- Actions pinned by SHA in workflows.

## 6. Build / deploy / CI

- .github/workflows/ci.yml - push main + PRs; jobs: check (sync, ruff, ty, lint-imports, pytest, `eval --min-pass-rate 0.05`), action self-test (`uses: ./`), plus 3 more jobs; permissions contents: read.
- .github/workflows/release.yml - build, upload-artifact, PyPI publish via pypa/gh-action-pypi-publish.
- .github/workflows/freeze.yml - cron 8th monthly, freezes labelled CI breaks.
- .github/workflows/loop.yml - cron 15th monthly, the rule-change gate.
- .github/workflows/monitor.yml - cron daily 06:17 UTC, live monitor (writes ledger).
- .github/workflows/triage.yml - runs ./triage on failures.
- .github/ISSUE_TEMPLATE/{bug_report,feature_request}.md, pull_request_template.md
- Release process doc: docs/release.md, CHANGELOG.md, docs/release-notes-0.5.0.md.
- Deploy: Lambda container via terraform/; telemetry container via Dockerfile.

## 7. Test layout

- tests/ - 46 py files (incl. conftest.py) + fixtures; pytest asyncio_mode=auto, testpaths=["tests"].
- Flat test_*.py per feature. By area: agent/runtime (test_resume, test_resume_kill, test_executor, test_budget_and_provider, test_orchestrator, test_prompt_approval, test_crash_fuzz, test_tools, test_tracing), eval/stats (test_sweep, test_stats, test_conformal, test_compare, test_mutation, test_scenarios, test_ladder, test_live_ladder), CI/monitor (test_github_actions, test_ci_benchmark, test_ci_baselines, test_freeze, test_loop, test_loop_gate, test_monitor, test_canary, test_action, test_diff), providers (test_claude_code, test_claude_code_loop, test_langgraph, test_retrieval, test_rca_benchmarks), surfaces (test_surfaces, test_web, test_telemetry_http, test_demo, test_dashboard, test_lambda_terraform), meta (test_contracts, test_audit, test_rule_audit, test_rule_states, test_finetune, test_microagent, test_events).
- tests/test_contracts.py enforces application uses anthropic data types but never the client (import-linter cannot).
- tests/fixtures/ (24 files): claude_code_005_denied_rollback.jsonl, diff_a/b.jsonl, ledger-2026-12-09.jsonl, openrca/{Bank,Market,Telecom}, rcaeval/RE2-OB.
- No coverage config; no integration/live marker; live tests use mocked transports.

## 8. Constraints known from docs

From CLAUDE.md:
- Never run model-backed evals/sweeps without being asked (real spend). No-key commands are safe.
- results/ and scenarios*/ ground truth are committed evidence; do not regenerate or edit. Ground truth is committed before any run.
- README/doc figures must match committed rows; recompute with `uv run rootcause report <sweep-dir>`.
- One change per PR; tests that fail without the change; do not commit/push unless asked.
- Line length 100; ruff select E,F,I,B,UP,ASYNC,RUF; ty check; python >= 3.14.

From README / docs:
- Native Anthropic tool_use path tested only against a mocked transport; first live run pre-registered (docs/native-anthropic-prereg.md), not done. Costs are list-price estimates.
- Tool delivery: read-only tools retry; others run at most once with an intent row written first (application/executor.py). Trust from caller's read-only list, not server hints.
- Triage action uses a read-only token and never checks out the PR.
- Rules abstain until they pass a stop rule (docs/rules-stop-rule-prereg.md); loop reports no change for lack of labelled breaks (docs/loop.md).
- Harness failures are retried, never counted as wrong answers; CI checks the oracle passes every scenario.
- Preregistrations (committed before runs): docs/{conformal,external-rca,monitor-live,native-anthropic,rules-stop-rule}-prereg.md, finetune/{PREREGISTRATION,OPEN_WEIGHT_PREREG}.md, audit/PREREGISTRATION.md, results/litmus/2026-12-05-loop-prereg.md.
- Specific figures to verify against rows: README L45 (21 injection runs), L89 (117 held-out, 94.9% balanced accuracy, seed 20261209), docs/results.md, docs/ci-benchmark.md, docs/live-scale.md.
- Other docs: docs/decisions.md, docs/actions.md, docs/monitor.md, docs/live-sets.md, docs/rule-audit.md, docs/rule-audit-tables.md, docs/posts/{draft-writeup,show-hn}.md, SECURITY.md.

## 9. Committed evidence (DO NOT MODIFY)

- results/ (133 files): top-level claude-code-opus-5-5-high.{json,md,answers.jsonl}, heuristic.{json,md}, cost-breakdown.txt; results/litmus/ (9 md); results/retrieval/ (2 md); results/sweeps/ (22 sweep dirs: ci-dev-brief, ci-dev-pilot, ci-test, cv-fold0..4, external-heldout, langgraph, litmus-brief*, loop*, models-and-retrieval, rule-suite*).
- scenarios/ (174 files, ground truth; 001..00N + ci-* dirs, 5-8 files each); scenarios-external/ (40; x01..x08); scenarios-rule-dev/ (40; dev-*); scenarios-rule-v2/ (40; v2-*). Ground truth committed before any run.
- benchmarks/ci/ (1516 files): dev/ (51 scenarios x5 files), test/ (585 files, held-out), provenance/ (168 dirs: commits.json, fix.json, run.json.gz, scenario.mined.yaml), labels.csv, verdicts.csv, excluded.csv, README.md. Held-out test set: treat as sealed.
- sweeps/ (48 files): sweep configs (*.yaml), sweeps/litmus/, sweeps/litmus-rule-suite-2026-11-05/, sweeps/briefs/ci-cite-commit.txt. Configs pair with results/sweeps dirs; treat as evidence.
- corpus/ (38): postmortems PM-001..PM-037.md, qrels.yaml (retrieval ground truth).
- finetune/cv/ (23 data files: folds.json, fold0-4 train.jsonl, lora run.json, results/*, sweep-fold*.yaml), finetune/single-commit-test.txt, finetune/RESULTS.md.
- monitor-backfill/ (ledger.jsonl, live.md, index.html), docs/monitor-canaries.csv, docs/monitor-repos.txt, docs/examples/, docs/img/.
- Pre-existing audit/ dir (PREREGISTRATION.md, README.md, blank.csv, sheet.html) is the project's own rater audit, unrelated to this audit; this run adds only audit/2026-12-17/.
- audit-run output goes under audit/2026-12-17/ only.

## 10. Proposed slicing (6 areas, each under ~40 files; evidence excluded from all)

Counts are tracked files; evidence directories in section 9 are out of scope for editing and read only as needed to verify claims.

- A1 core: domain + application - 36 files
  - src/rootcause/domain/ (6), src/rootcause/application/ (30)
  - Lenses: one-way doors, coupling, layer leaks, stats/gate correctness.
- A2 edges: adapters + composition + interfaces - 26 files
  - src/rootcause/adapters/ (21), src/rootcause/composition.py (1), src/rootcause/interfaces/ (4)
  - Lenses: vendor coupling, secrets/env, subprocess, wiring complexity (composition.py is 1857 lines), web surface and quota.
  - Bundled data src/rootcause/demo/ (21 files) is evidence-like fixtures; skip.
- A3 build / deploy / CI / packaging - 30 files
  - .github/ (10), terraform/ (7), Dockerfile, .dockerignore, action.yml, triage/action.yml, diff/action.yml, marketplace/triage-action/ (2), pyproject.toml, uv.lock, .python-version, .gitignore, gemini-extension.json, llms-install.md
  - Lenses: twelve-factor, supply chain, permissions, pinning, dependabot gaps, release path.
- A4 offline tooling - 33 files
  - scripts/ (16), micro/ (2), finetune/ excluding finetune/cv/ data and results (15: py, sh, requirements, md)
  - Lenses: out-of-package code, untested scripts, spend risk, separate dependency env.
- A5 tests - 46 files
  - tests/test_*.py and tests/conftest.py (46); tests/fixtures/ is evidence-like input, skip.
  - Lenses: coverage vs the layers, flaky/mocked-only live paths, contract tests.
- A6 docs and claims - 36 files
  - docs/ (31 incl. images and examples), README.md, CHANGELOG.md, CONTRIBUTING.md, SECURITY.md, CLAUDE.md
  - Lenses: claims vs committed rows (verify with `uv run rootcause report <sweep-dir>`, read-only), stale docs, preregistration consistency.

Totals: 36 + 26 + 30 + 33 + 46 + 36 = 207 files in scope; 46 is over the ~40 guideline for A5 (split test_[a-l]* / test_[m-z]* if needed).
Safe commands for auditors: `uv run ruff check .`, `uv run ty check`, `uv run lint-imports`, `uv run pytest -q`, `uv run rootcause eval --min-pass-rate 0.05`. Do not run sweeps, loop, monitor, freeze, or any model-backed command.
