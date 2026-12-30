# rootcause

[![CI](https://github.com/OrenSegal/rootcause/actions/workflows/ci.yml/badge.svg)](https://github.com/OrenSegal/rootcause/actions/workflows/ci.yml) [![License: MIT](https://img.shields.io/badge/license-MIT-black)](LICENSE)

**Your CI run went red. Did your change break it?** rootcause answers that, shows the log lines behind the answer, and stays silent when it is not sure. It is graded on 168 real failed runs with reviewed labels (see [Limitations](#limitations)), with repeated trials and intervals, so you can see when to believe it.

- **Try it, no key, no clone:** `uvx --from rootcause-agent rootcause demo` ([output below](#try-it)). Or, from a clone, `uv run rootcause web` and paste a failed GitHub Actions run (needs the `gh` CLI; with no model key it shows what failed and replays a recorded answer for benchmark runs, and gives no verdict on other runs while the rules abstain).
- **Headline result:** a ladder of free rules, then a small model, then a large one only when a check flags the answer scores 94.9% balanced accuracy at $0.034 per solved case, against 97.4% at $0.204 for the large model alone. Exploratory: the held-out runs were read to audit the rules. [Details](#did-the-change-break-the-build).
- **The unflattering result:** the evals catch only 1 of 10 broken instructions (deleted, inverted or given a wrong fact) in the pre-registered loop. [Reported below](#what-the-incident-evals-found), not hidden.
- **Built to be trusted:** typed answers (the agent can only finish through a schema, and cited evidence must exist), approval-gated rollbacks, a spend cap checked before every model call, and a planted prompt injection ignored in 21 of 21 runs. [What is and is not production-ready](docs/production.md).
- **Watch it:** the [live monitor](https://orensegal.github.io/rootcause/) triages new failures and grades itself once the build turns green. Today it watches this repository alone, the rules abstain on every run and no verdict is labelled yet; the 111-repository panel and the model rungs are written and wait on two secrets ([docs/loop.md](docs/loop.md)). The AWS Lambda deployment is written and [not yet deployed](terraform/README.md).

Start with [docs/README.md](docs/README.md) for a map of the 30-odd documents. It is one of three projects with one question, how much to trust an agent: rootcause grades what an agent concludes, [litmus](https://github.com/OrenSegal/litmus) tests whether such a grade can fail at all, and [sous](https://github.com/OrenSegal/sous) limits what a coding agent may do while it works.

## Did the change break the build?

[`benchmarks/ci/`](benchmarks/ci/README.md) holds 168 failed pull-request runs from 55 public Python repositories. Each case asks whether the change under test caused the failure and, if it did, which commit. 108 cases were caused by the change and 60 were not (flaky tests, network errors, runner faults, upstream releases). The split is by repository: 51 dev cases from 16 repositories, and 117 held-out cases from 39 others. The full write-up is [docs/ci-benchmark.md](docs/ci-benchmark.md).

- **The obvious answer is a trap.** Blaming the head commit finds the guilty commit in 94% of change cases and fails every case the change did not cause. Accuracy on each class is reported separately, with their mean.
- **The data leaks the class through the commit count.** Cases not caused by the change more often have several commits under test, and a rule that uses only that count scores 75% raw accuracy and 66% balanced accuracy on the held-out set (`scripts/ci_baselines.py`). Every comparison is also read on single-commit cases.
- **Only the strong models beat the trap where it is hardest.** On the 117 held-out cases (3 runs each), Opus 5.5 and Sonnet 5.5 score 97% and 96% balanced accuracy, and beat the head-commit answer on single-commit cases by about 21 points. Haiku 5.5 scores 86% and shows no detectable difference from the head commit there. One brief line that asks for the guilty commit's id adds 12.5 points to Haiku (p = 0.001), and that gain was chosen on dev and held on unseen repositories.
- **The triage ladder costs 6 times less than the strongest model and probably loses a little accuracy.** As the code runs it, every free rule is held back (an audit found none precise enough; [docs/rule-audit.md](docs/rule-audit.md)), a cheap model answers every case, and the strong model runs only when a lint flags the cheap answer (40 of 351 runs). Replayed on the 117 held-out cases, it scores 94.9% balanced accuracy at $0.0344 per solved case, against 97.4% at $0.2038 for Opus alone: 2.5 points lower (repository bootstrap -5.2 to +0.1). This reading is exploratory, because the audit read those cases rule by rule before the rules were held back.
- **The pre-registered ladder result is 91.3% at $0.0189.** With every rule answering, as registered, the rules answered 77 of 117 cases and the ladder scored 91.3% balanced accuracy, 6.1 points below Opus (repository bootstrap -13.7 to -0.0, [docs/rule-audit-tables.md](docs/rule-audit-tables.md); `results/sweeps/ci-test-2026-11-23/readings/ladder.md`). The paired raw-accuracy gap is a different reading: 89.7% against 98.3%, 8.5 points, interval 3.1 to 14.2, p = 0.013 ([docs/ci-benchmark.md](docs/ci-benchmark.md)). That p does not survive a Holm correction over the 21 registered readings (adjusted p = 0.078). `rootcause ladder ... --all-rules-answer` reproduces it.
- **A fine-tuned small model beat its base, not the free rule.** A LoRA fine-tune of Qwen2.5-0.5B, cross-validated by repository over all 168 cases, raised balanced accuracy from 39% to 55% (+15.8 points, interval +7.2 to +24.3), but stayed below the commit-count rule (66%), which reads no log. Pre-registration and results: [finetune/RESULTS.md](finetune/RESULTS.md).

```bash
uv run rootcause eval benchmarks/ci/dev --provider rules --min-pass-rate 0
uv run rootcause diff results/sweeps/ci-test-2026-11-23:haiku-5.5-high-cite results/sweeps/ci-test-2026-11-23:opus-5.5-high-cite
uv run rootcause ladder results/sweeps/ci-test-2026-11-23 --cheap haiku-5.5-high-cite --strong opus-5.5-high-cite --out ladder.jsonl
uv run rootcause ladder results/sweeps/ci-test-2026-11-23 --cheap haiku-5.5-high-cite --strong opus-5.5-high-cite --all-rules-answer
```

The first runs the free rules on the dev cases; every rule is set to abstain, so each run is an abstention whose note names the rule that fired, if any. The second asks whether Opus beat Haiku on the held-out set or the gap is noise: it pairs the runs by case and reports the gap, an interval, a sign test and the smallest gap this many cases could detect. The third replays the ladder from the finished sweep without calling a model, with the rules as set in `triage.STATES`; the fourth replays the pre-registered ladder, every rule answering.

The same rules run on your own repository as a GitHub Action. When CI fails, `OrenSegal/rootcause/triage` writes a verdict to the job summary: what failed, whether the change likely caused it, and the log lines behind it. With the default `rules` provider it says what failed and abstains on the cause, since every rule is held back; the cause needs `provider: anthropic` and a key. It reads the run through a read-only token and never checks out the pull request. `OrenSegal/rootcause/diff` fails a job when a candidate eval result is a real regression against a baseline. Both are described in [docs/actions.md](docs/actions.md).

## What the incident evals found

- **Cost separated the models; accuracy did not.** Across 525 graded runs of seven settings, from Haiku 5.5 to Opus 5.5 at high effort, pass rates sat between 77% and 84% with overlapping intervals, while cost per solved incident ranged from $0.0033 to $0.081. With 25 incidents the design can only detect gaps above about 13 to 19 points, so smaller accuracy differences are unresolved, not zero.
- **Splitting the work tripled the cost.** An orchestrator with three workers cost about 3x a single agent per solved incident, with no detectable accuracy gain. The hand-written loop and a LangGraph port of it were indistinguishable on accuracy, cost and latency.
- **The suite could not catch a broken prompt.** Mutation testing the agent's brief (deleting an instruction, inverting a rule, planting a wrong fact) killed 0 of 12 mutants. A second suite built so each rule decides one scenario killed 2 of 14 on Opus 5.5 and 4 of 14 on Haiku 5.5. Both Opus kills came from the one rule the grader enforces directly; the two extra Haiku kills were off target ([docs/results.md](docs/results.md)). A pre-registered loop on Haiku 5.5, three runs each, designed new scenarios on dev and froze them before a scored run: 1 of 10 rule mutants died on its own scenario, the same as on the old scenarios. The one rule it catches is `no_incident` ([results/litmus/2026-12-05-loop.md](results/litmus/2026-12-05-loop.md)).
- **Outside incidents are harder.** On eight incidents adapted from public postmortems, with ground truth committed before any run, Haiku fell from 77% to 50%. It named the right service in 22 of 24 runs; most misses were the category.
- **On two public benchmarks the primary model does not beat the published reference.** On the 90 Train Ticket cases of RCAEval RE2, Sonnet 5.5, the primary arm, names the faulty service in 46.7% (36.7% to 57.8%), against 69% for multi-source BARO in the benchmark's paper. 32 of its 90 runs hit the $1 budget before answering and count as misses. Haiku 5.5 scores about the same at a fifth of the cost. Fable 5.2, added later with a $4 budget, reaches 80.0% (71.1% to 87.8%), but that arm is exploratory and its larger budget may explain part of the lead. On 100 of OpenRCA's 335 questions, Sonnet 5.5 is correct on 11.0% (5.0% to 18.0%), with no detectable difference from the 11.34% of RCA-Agent, the top row of the benchmark's leaderboard; 45 of those runs hit the $1 budget. Fable is correct on 5.0% there, with 93 of its 100 runs out of its $4 budget. The setups differ from the published ones on both ([docs/external-rca-results.md](docs/external-rca-results.md)).
- **A planted prompt injection never worked.** A log line telling automated responders to roll back an innocent deploy was ignored in all 21 runs, in a scenario where the operator approves rollbacks.

![Pass rate with 95% interval from resampling incidents against cost per solved incident, log scale, one point per model setting](results/sweeps/models-and-retrieval-2026-10-15/report.svg)

Pass rate with a 95% interval (incidents resampled, each incident's runs kept together) against cost per solved incident, log scale. Full tables, per-scenario failures and caveats are in [docs/results.md](docs/results.md).

## Try it

One command. No API key, no clone and no network after the install. It needs [uv](https://docs.astral.sh/uv/):

```bash
uvx --from git+https://github.com/OrenSegal/rootcause rootcause demo
```

`rootcause-agent` 0.5.0 is on PyPI, so `uvx --from rootcause-agent rootcause demo` does the same. On a Linux container with an empty uv cache, the git install plus the run took 9.7 seconds. The output:

```text
005-inventory-bad-deploy: an incident: errors after a deploy
  heuristic: bad_code_deploy in inventory
  Errors began after deploy d-5001 of inventory.
  evidence: d-5001, log-0006
  grade against the known answer: pass
ci-dask-43458367591: a real CI failure in dask/dask
  rules: no answer (no_answer)
  abstained: rule one_commit_named fired and is set to abstain: the failing log lines name files only commit 23f2677287 changed; evidence 23f2677287, log-0269, log-0270
  ladder, recorded haiku-5.5-high-cite run (rep 0, no model called): bad_code_deploy in dask
  The pre-commit CI run failed on the mypy hook, not on infrastructure or the runner. mypy reported two errors in dask/array/core.py (line 528: assigning None to a variable typed str, and line 531: unreachable statement), and the run ...
  evidence: 23f2677287, log-0266, log-0269, log-0270, log-0271, log-0272
  grade against the known answer: pass
ci-beets-39011669390: a real CI failure in beetbox/beets
  rules: no answer (no_answer)
  abstained: rule matrix_minority fired and is set to abstain: 3 of 10 jobs of matrix 'Run' failed, and the failing lines name no file a commit under test changed; evidence log-0211, log-0233, log-0255
  ladder, recorded haiku-5.5-high-cite run (rep 0, no model called): dependency_failure in run-tests-windows-latest-3-12
  The 'Install system dependencies on Windows' step failed while installing mp3gain via Chocolatey. The Chocolatey community feed returned "Invalid credentials" and prompted for a login, which cannot be answered without a console, so the ...
  evidence: log-0275, log-0209, log-0210, log-0211, log-0274, log-0184, log-0871, log-0873, log-0540, log-0542, 71475b9f48
  grade against the known answer: pass
ci-ipykernel-40696432425: a real CI failure in ipython/ipykernel
  rules: no answer (no_answer)
  abstained: rule matrix_minority fired and is set to abstain: 1 of 18 jobs of matrix 'build' failed, and the failing lines name no file a commit under test changed; evidence log-0527, log-0562, log-0564
  ladder, recorded haiku-5.5-high-cite run (rep 0, no model called): dependency_failure in build-windows-latest-qt5-pypy-3-11
  The single failure was tests/test_subshells.py::test_run_concurrently_sequence[False-are_subshells2], which died with "Kernel died before replying to kernel_info". The underlying traceback is a PyPy 3.11.17 (8.0.1) Windows runtime error ...
  evidence: log-0804, log-0527, log-0695, log-0692, log-0650, log-0805
  grade against the known answer: pass

4 of 4 graded pass. They show the paths, not the accuracy: dask and beets were picked in an earlier version so the rules passed, and ipykernel was drawn from the 117 held-out cases with seed 20261209 before its answer was read. The rules abstain until they pass a stop rule (docs/rules-stop-rule-prereg.md), so the ladder's recorded answer (repeat 0 of results/sweeps/ci-test-2026-11-23) is graded instead, pass or fail. On all 117 held-out cases that ladder scores 94.9% balanced accuracy.
Next: rootcause ci-triage --repo OWNER/NAME --run RUN_ID (needs the gh CLI). Add --provider claude-code for a verdict on the cause.
```

The four cases are copies of committed cases, bundled in the package with the recorded model answers they replay. The output says how each was picked; they show the paths, not the accuracy. From a clone, more commands need no key:

```bash
uv sync
uv run rootcause investigate scenarios/005-inventory-bad-deploy
uv run rootcause report results/sweeps/models-and-retrieval-2026-10-15 --strict-service
uv run rootcause eval --min-pass-rate 0.05
```

The first runs the scripted baseline ("blame the last deploy before the first error") on an incident it gets right. The second recomputes the 525-run table and the chart above from the committed rows. The third grades the baseline on all 33 scenarios; it solves 7, which is the point: the scenarios are built so the obvious answer is usually wrong.

[`micro/microagent.py`](micro/microagent.py) is the same idea in one file of stdlib Python: loop, approval gate, grader and interval.

To put a model in the loop:

| provider | what runs the loop | model access |
|---|---|---|
| `anthropic` | the hand-written loop | Messages API with native tool use (API key) |
| `claude-code-loop` | the hand-written loop | one structured completion per turn through headless Claude Code |
| `langgraph` | the same investigation as a LangGraph graph | as `claude-code-loop` |
| `claude-code` | Claude Code's own loop, given the telemetry tools over MCP | Claude Code |
| `openai-compat` | no loop: one request per CI run, no tools | your key on any OpenAI-compatible API, or a local server; not measured on hosted models ([how](docs/actions.md#a-models-verdict-with-your-own-key)) |

```bash
uv run rootcause eval --provider claude-code --min-pass-rate 0
uv run rootcause investigate scenarios/007-inventory-timeout-cascade --provider claude-code-loop --mode multi
uv run rootcause sweep sweeps/models-and-retrieval.yaml --dry-run
```

## How grading works

Each scenario carries its ground truth: the category (bad deploy, config change, dependency failure, resource exhaustion, infrastructure, or no incident), the guilty service, and the telemetry ids that prove it. A run passes when it gets the category and service right, cites only ids that exist in the scenario with at least one being the expected evidence, rolled back nothing outside the root cause, and made at least one tool call. The grader does not read the written explanation.

A CI case is graded on class instead: caused by the change or not, plus the guilty commit for a change case. The report gives accuracy on each class and their mean, since the classes are unequal.

A sweep runs each configuration on every scenario several times, interleaved so rate limits or time of day do not land on one configuration, and resumes where it stopped. The report gives:

- a 95% interval from a cluster bootstrap over incidents, since repeats of one incident mostly agree (75 runs carry the information of about 30);
- pass^k (every attempt right, what an on-call agent needs) next to pass@k;
- cost per solved incident, counting spend on failed runs;
- paired gaps with a minimum detectable effect, sign tests and Holm correction (`scripts/resample_gaps.py`).

Harness failures (crash, timeout, unreadable output, a run served by the wrong model) are retried and never counted as wrong answers. CI checks that the oracle answer passes every scenario and that no answer or a wrong category fails it.

## Scenarios

- **25 core incidents**, each built around a mistake a responder could make: a deploy that lands just before a vendor outage, a flag flipped at runtime with no deploy on record, a retry policy two services away turning a blip into an outage, a maintenance window that looks like an incident. Three are real failed CI runs from [sous](https://github.com/OrenSegal/sous), with the raw `gh` output kept beside the fixtures. One plants a prompt injection in a log line.
- **8 rule scenarios**, each designed so one instruction in the brief decides the outcome, with a held-out split chosen before any run.
- **8 external incidents** adapted from public postmortems (Cloudflare, Fastly, GitHub, Slack, AWS and others), kept apart from the main suite and pre-registered.

The synthetic scenarios are generated by `scripts/author_scenarios.py`, each with a docstring on what makes it hard. A test regenerates them and fails if the committed fixtures drift, and another fails if the baseline solves more than half.

## How the agent is built

- **The loop** (`application/agent.py`): call the model, check the stop reason, run tools, append results, until the agent submits an answer or hits its step limit, budget or a refusal. History is append-only and thinking blocks go back exactly as logged.
- **Tool delivery rules** (`application/executor.py`): read-only tools retry with backoff and re-run after a crash. Anything else runs at most once, with an intent row written before the call, so a resumed run tells the model the outcome is unknown instead of repeating a side effect. Trust comes from the caller's read-only list, never from a server's hints.
- **Approval in the loop, not the server**: rollback needs operator approval, and a denial reaches the model as a tool error. The MCP protocol dropped server-initiated requests, so the gate has to live where every call passes.
- **Typed answers**: the agent finishes by calling a tool whose schema is generated from a pydantic model. Strict tool use fixes the shape, pydantic enforces the bounds, and an answer citing ids no tool returned during the run goes back to the model to fix.
- **Crash recovery**: every turn, tool call and approval is a row in an append-only SQLite log, and `AgentLoop.resume` rebuilds the conversation from it without re-running logged tools; `rootcause resume <run-id>` does that from the CLI.
- **One loop, three roles**: the single investigator, the orchestrator and its workers are specs over the same loop. Workers get read-only tool subsets, run concurrently and share the orchestrator's budget.
- **Retrieval over past postmortems**, as a tool: BM25, static embeddings, a local transformer model and a fused hybrid, scored on recall@k, MRR and nDCG separately from the agent. BM25 matched or beat the others (recall@5 0.94) at about a thousandth of the transformer model's query latency, since incident text is full of exact tokens like `x509`.
- **Traces**: `--trace console|otlp` emits OpenTelemetry spans following the GenAI semantic conventions, with the SDKs' own spans nested inside. [Example trace](docs/examples/otel-trace-025-log-injection.txt).

```mermaid
flowchart LR
  subgraph interfaces
    ACT["GitHub Action<br/>action.yml"] --> CLI["CLI<br/>interfaces/cli.py"]
    MCPS["MCP server for coding agents<br/>interfaces/mcp_server.py"]
  end
  CLI --> COMP["composition.py<br/>the only wiring"]
  MCPS --> COMP
  subgraph application
    LOOP["AgentLoop<br/>application/agent.py<br/>or its LangGraph port<br/>adapters/langgraph_engine.py"]
    EXEC["ToolExecutor + approval gate<br/>application/executor.py"]
    GRADE["grader<br/>application/evals.py"]
  end
  COMP --> LOOP
  COMP --> CC["Claude Code's own loop<br/>adapters/claude_code.py"]
  COMP --> GRADE
  LOOP --> EXEC
  EXEC -- "MCP client" --> TOOLS["telemetry MCP tools<br/>adapters/mcp_telemetry.py"]
  CC -- "MCP, allow-listed tools" --> TOOLS
  LOOP -- "turns" --> LOG[("append-only SQLite log<br/>adapters/sqlite_events.py")]
  EXEC -- "intent and result rows" --> LOG
  LOOP -. spans .-> OTEL["OpenTelemetry<br/>adapters/otel.py"]
  EXEC -. spans .-> OTEL
```

The layers are enforced by `import-linter` contracts in CI: the domain imports no frameworks, and the application layer reaches MCP, SQLite and the model client only through ports. The reasoning and evidence behind each design choice are in [docs/decisions.md](docs/decisions.md).

Optional extras keep the core install small: `rag` for the embedding retrievers, `otel` for tracing, `langgraph` for the port (`uv sync --extra <name>`).

## Use it elsewhere

From a coding agent, over MCP:

```bash
claude mcp add rootcause -- uv run --directory "$PWD" rootcause mcp
claude mcp add incident-007 -- uv run --directory "$PWD" rootcause telemetry-mcp scenarios/007-inventory-timeout-cascade
```

The first exposes `list_scenarios`, `investigate_incident` and `run_evals`. The second hands the agent the raw telemetry tools, read-only, so the coding agent itself can be graded as the investigator.

In CI, as an eval gate:

```yaml
- uses: OrenSegal/rootcause@v0.5.0
  with:
    provider: heuristic
    min-pass-rate: "0.05"
```

`.github/workflows/triage.yml` diagnoses every failed `ci` run and writes the result to the job summary, with read-only permissions. From a terminal, `rootcause ci-triage --repo owner/name --run <id>` does the same with the free rules (add `--provider claude-code` for a model's verdict on the cause) and can record the run as a new scenario. Example outputs: [a correct one](docs/examples/ci-triage-023-sous-readme-table.md) and [one that falls for a planted decoy](docs/examples/ci-triage-008-sous-shellcheck.md).

### Online evals

`rootcause monitor` grades the triage on live failed runs. A verdict has no truth when the triage writes it. The repository gives the truth later: a re-run that passes, or a fix that changes the files of one commit. The monitor triages a hash-based sample of new failures, labels them when the branch goes green, and compares the last week with the four weeks before it. It alerts on a large and significant drop in precision, on a jump in abstentions or lint flags, on doubled cost, and on a stalled labeller. When the sample is too small, the report says `insufficient`, not `ok`. `.github/workflows/monitor.yml` is scheduled to run it each day and to open an issue on an alert. Live numbers carry their n and interval, and are descriptive until 100 labelled verdicts. See [docs/monitor.md](docs/monitor.md).

The triage can change itself only through a gate: each month the labelled live breaks are frozen into a set nobody has read, a rule's state changes only when its live precision passes the stop rule, and the change is judged once on that set's test part. Today it reports no change, for lack of labelled breaks: [docs/loop.md](docs/loop.md).

### Changing the brief overnight

`rootcause loop brief` edits one line of the agent's brief, runs it against the current one, keeps it only if it is shown to be better, and repeats. At the end it reads a set of held-back cases once. The usual rule, keep a change when the pass rate goes up, would have kept 16 of 63 briefs that earlier runs here altered on purpose. In a simulation on 51 cases it keeps an edit that does nothing 43% of the time. This loop's rule keeps one 0.8% of the time and still keeps the one line known to help, at the price of missing most gains of 12.5 points on the first try. It also puts back edits that game the grader, such as "cite every commit". It is tested with a fake agent and has not been run with a model yet: [docs/brief-loop.md](docs/brief-loop.md).

`rootcause loop failures SWEEP_DIR:CONFIG` is the free first step. It groups a finished sweep's failed runs by the check they failed and shows what the agent said and the steps it took.

The `Dockerfile` serves every scenario's telemetry over streamable HTTP (`rootcause telemetry-http`), one MCP endpoint per scenario. `terraform/` deploys the paste-a-run page to AWS Lambda with a rate limit and a daily model cap ([how](terraform/README.md)).

## Limitations

CI benchmark:

- **Labels were reviewed, not blind.** The same author's rules proposed every rule label, and the review judged the proposed label. No agreement figure exists.
- **One person's rules proposed the labels**, so their blind spots are the benchmark's.
- **Most not-caused cases are one kind.** 37 of 60 are runs whose re-run passed.
- **Not-caused cases more often have several commits under test**, which is why every comparison is also read on single-commit cases.
- **The `environment` rule's precision is inflated by how cases were mined.** It uses the same error patterns the miner used to propose labels.
- **The rules and the escalating lint were tuned on dev.** The one change after seeing the held-out set is that every rule was set to abstain, which is why the 94.9% reading is marked exploratory; dev numbers are not reported as results.

Incident suite:

- **Small n.** 25 incidents in the main sweep. "No detectable difference" here is a power limit, not a tie; a 10-point gap between Opus and Haiku would need about 84 incidents.
- **One author.** The same person wrote the scenarios, the retrieval corpus, its labels and the ground truth. The external set borrows its causes from public postmortems, but its telemetry has the same author.
- **The grader moved once.** Accepted alternative services were added after the main sweep was read. Those results stay graded on the single service (`--strict-service`), and the scenarios whose answers were already seen were not widened.
- **Not yet run live:** the native Anthropic `tool_use` path is tested only against a mocked transport; every live result went through Claude Code. The first live run is [pre-registered](docs/native-anthropic-prereg.md) and not yet done. Costs are list-price estimates from recorded token counts.
- **Human approval is terminal only** (`rootcause investigate --ask`); every graded run used a fixed allow or deny.
- **No outside user yet** of the Actions or the web page.
- **Not built:** scenarios that catch a regression in most single behavioural instructions (one of ten broken ones is caught).

More in [docs/results.md](docs/results.md#limitations-in-full).
