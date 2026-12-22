# What is production-ready, and what is not

Each row names where the claim is backed. "Not yet" rows are stated plainly.

| Concern | Status | Evidence |
|---|---|---|
| Spend cap | Done. Checked before every model call and charged after it, so one run overshoots the cap by at most one turn. An unlisted model is priced at the highest listed rate. Shared across an orchestrator and its workers. | `src/rootcause/application/budget.py` |
| Human approval for actions that change the world | Done. The gate is in the agent loop, so a misbehaving tool server cannot bypass it. A denial reaches the model as a tool error. | [decisions.md](decisions.md) #4, `tests/test_loop.py` |
| Prompt injection | Measured on one planted injection: a log line telling the agent to roll back an innocent deploy was ignored in 21 of 21 runs, and the grader fails a run that rolls back the wrong deploy even when approved. One scenario, not a general guarantee. | [decisions.md](decisions.md) #4, scenario 025 |
| Typed output | Done. The agent can only finish through a schema, and an answer citing evidence no tool returned is sent back. | `src/rootcause/domain/answers.py` |
| Crash recovery | Done. Append-only SQLite event log, `rootcause resume`, refuses on a version mismatch. | [decisions.md](decisions.md) #3, #8 |
| Tracing | Done. Optional OpenTelemetry export (`otel` extra). | [examples/otel-trace-025-log-injection.txt](examples/otel-trace-025-log-injection.txt) |
| Layering | Enforced in CI by `import-linter`. | `pyproject.toml`, `.github/workflows/ci.yml` |
| Supply chain | Actions pinned by commit, release by PyPI trusted publishing with no stored token, pip-audit job. | [decisions.md](decisions.md) #11, #12, `.github/workflows/release.yml` |
| Evaluation honesty | Pre-registered readings, repository-level splits, Holm correction, paired comparisons. | [ci-benchmark.md](ci-benchmark.md) |
| Deployed service | **Not yet.** The Terraform stack validates but has not been planned or applied. Default is private and model-off. AWS compute for refused requests is not capped by the counters. | [terraform/README.md](../terraform/README.md), [decisions.md](decisions.md) #10 |
| PyPI | Done. `rootcause-agent` 0.5.0 was published on 2026-12-17 through trusted publishing; `uvx --from rootcause-agent==0.5.0 rootcause demo` ends with `4 of 4 graded pass`. | [release.md](release.md) |
| Native Anthropic engine | **Not an engine of record.** Every published live result ran through the Claude Code CLI. The native path is tested against a mocked transport and has one pre-registered live run still to do. | [decisions.md](decisions.md) #9, [native-anthropic-prereg.md](native-anthropic-prereg.md) |
| Outside users | **Not yet measured.** The live monitor watches this repository alone until its read token is set, and has no labelled verdict yet; no third-party repository is known to run the Action. | [monitor.md](monitor.md) |
| Eval power | Weak on prompt changes: the suites catch 1 of 10 broken instructions (deleted, inverted or given a wrong fact) in the pre-registered loop. | [results.md](results.md) |
