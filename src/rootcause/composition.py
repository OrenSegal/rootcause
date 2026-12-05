"""Composition root: the one module that wires adapters to the application.

Interfaces (CLI, MCP server) call these functions and never construct adapters
themselves, so each wiring decision is made in one place.
"""

import asyncio
import time
from collections.abc import AsyncGenerator, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import replace
from datetime import datetime
from enum import StrEnum
from functools import cache
from pathlib import Path
from typing import Any, Literal

from mcp.server import MCPServer
from pydantic import BaseModel
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from rootcause.adapters import anthropic_provider, heuristic
from rootcause.adapters import benchmark_versions as bv
from rootcause.adapters import monitor_github as mg
from rootcause.adapters import monitor_ledger as ledger_io
from rootcause.adapters.claude_code import ClaudeCodeHarness
from rootcause.adapters.claude_code_completion import ClaudeCodeCompletion
from rootcause.adapters.corpus import load_corpus, load_qrels
from rootcause.adapters.fixtures import (
    SCENARIO_FILE,
    discover,
    load_case,
    load_scenario,
    write_case,
)
from rootcause.adapters.fixtures import (
    load_sweep_spec as load_sweep_spec,  # re-exported: the CLI may not import adapters
)
from rootcause.adapters.github_actions import GhCli, RawRun, case_from_raw
from rootcause.adapters.langgraph_engine import LangGraphEngine
from rootcause.adapters.mcp_telemetry import build_telemetry_server, telemetry_tools
from rootcause.adapters.openai_compat import OpenAICompatEngine
from rootcause.adapters.rules import RulesEngine
from rootcause.adapters.sqlite_events import SqliteEventLog, read_outcomes
from rootcause.application.agent import AgentLoop, RunResult, TokenUsage
from rootcause.application.agreement import AgreementReport, OfflineScore, offline_score
from rootcause.application.agreement import evaluate as evaluate_agreement
from rootcause.application.agreement import outcomes as live_outcomes
from rootcause.application.approval import StaticApproval
from rootcause.application.budget import Budget
from rootcause.application.diff import RunRecord
from rootcause.application.evals import Grade, SuiteReport, crash_grade, grade
from rootcause.application.executor import ToolCall
from rootcause.application.flywheel import QueueItem, ReviewedTruth, reviewed_truth
from rootcause.application.flywheel import queue as review_queue
from rootcause.application.grader_check import GraderCheck
from rootcause.application.grader_check import check as check_grader
from rootcause.application.investigator import SEARCH_POSTMORTEMS, investigator_spec
from rootcause.application.ladder import Attempt, Replay, replay
from rootcause.application.lints import LintRow, flags, lint_rows
from rootcause.application.monitor import (
    LiveLabel,
    LiveReview,
    LiveVerdict,
    MonitorReport,
    ReviewVerdict,
    join,
    sampled,
)
from rootcause.application.monitor import evaluate as evaluate_monitor
from rootcause.application.orchestrator import DispatchWorkers, orchestrator_spec
from rootcause.application.ports import EventLog, LLMProvider, Retriever, RunInfo, Tracer
from rootcause.application.retrieval_eval import RetrievalReport, evaluate
from rootcause.application.sweep import (
    ConfigSummary,
    Retrieval,
    Row,
    SweepConfig,
    SweepSpec,
    frontier,
    is_error,
    report_markdown,
    report_svg,
    summarize,
)
from rootcause.application.tracing import NullTracer
from rootcause.application.transcript import OUTCOME, TOOL_CALL
from rootcause.application.triage import rule_of as triage_rule
from rootcause.domain.answers import Diagnosis, Outcome
from rootcause.domain.scenario import Case, GroundTruth, Scenario, TruthClass, category_class
from rootcause.domain.store import TelemetryStore

PRICES = {**anthropic_provider.PRICES, **heuristic.PRICES}


class TraceExporter(StrEnum):
    NONE = "none"
    CONSOLE = "console"
    OTLP = "otlp"


class _Tracing:
    """The process-wide tracer. Off unless `configure_tracing` is called."""

    tracer: Tracer = NullTracer()


_tracing = _Tracing()


def configure_tracing(exporter: TraceExporter) -> None:
    if exporter is TraceExporter.NONE:
        return
    try:
        from rootcause.adapters import otel
    except ImportError as e:
        raise RuntimeError("tracing needs the otel extra: uv sync --extra otel") from e
    _tracing.tracer = otel.configure(exporter.value)


class ProviderName(StrEnum):
    HEURISTIC = "heuristic"
    RULES = "rules"  # deterministic CI triage that abstains unless a rule fires
    ANTHROPIC = "anthropic"
    CLAUDE_CODE = "claude-code"  # Claude Code runs the loop; single agent only
    CLAUDE_CODE_LOOP = "claude-code-loop"  # the hand-written loop, each turn through Claude Code
    LANGGRAPH = "langgraph"  # the same investigation on LangGraph, each turn through Claude Code
    # One request per CI case to an OpenAI-compatible server (vLLM, ollama): open and
    # fine-tuned models. --model names the served model; the URL is ROOTCAUSE_OPENAI_BASE_URL.
    OPENAI_COMPAT = "openai-compat"


class EffortLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    XHIGH = "xhigh"
    MAX = "max"


# What runs an investigation: a model behind the hand-written loop, or a harness
# that brings its own loop.
Engine = LLMProvider | ClaudeCodeHarness | LangGraphEngine | RulesEngine | OpenAICompatEngine
ProviderFactory = Callable[[], Engine]


def provider_factory(name: ProviderName, model: str, effort: EffortLevel) -> ProviderFactory:
    def make() -> Engine:
        if name is ProviderName.HEURISTIC:
            return heuristic.HeuristicProvider()
        if name is ProviderName.RULES:
            return RulesEngine()
        if name is ProviderName.OPENAI_COMPAT:
            return OpenAICompatEngine(model)
        if name is ProviderName.LANGGRAPH:
            return LangGraphEngine(ClaudeCodeCompletion(model=model, effort=effort.value))
        if name is ProviderName.CLAUDE_CODE_LOOP:
            return ClaudeCodeCompletion(model=model, effort=effort.value)
        if name is ProviderName.CLAUDE_CODE:
            return ClaudeCodeHarness(model=model, effort=effort.value, tracer=_tracing.tracer)
        return anthropic_provider.AnthropicProvider(model=model, effort=effort.value)

    return make


def open_events(path: Path | None = None) -> EventLog:
    """The event log: a SQLite file, or in memory when no path is given."""
    if path is None:
        return SqliteEventLog()
    path.parent.mkdir(parents=True, exist_ok=True)
    return SqliteEventLog(path)


def list_scenarios(root: Path) -> list[Scenario]:
    return [load_scenario(path) for path in discover(root)]


def find_case(root: Path, scenario_id: str) -> Case | None:
    path = root / scenario_id
    # The id can come from a calling agent: only a directory directly under the root counts.
    if path.name != scenario_id or path.parent != root:
        return None
    return load_case(path) if (path / SCENARIO_FILE).exists() else None


CORPUS = Path("corpus")


@cache
def make_retriever(mode: Retrieval, corpus: Path = CORPUS) -> Retriever | None:
    """One index per mode and process: dense modes load a model and embed the corpus."""
    if mode == "none":
        return None
    from rootcause.adapters import retrieval  # embedders import their extras lazily

    docs = load_corpus(corpus)
    keyword = retrieval.BM25Retriever(docs)
    match mode:
        case "bm25":
            return keyword
        case "static":
            return retrieval.DenseRetriever(docs, retrieval.StaticEmbedder())
        case "dense":
            return retrieval.DenseRetriever(docs, retrieval.TransformerEmbedder())
        case "hybrid":
            dense = retrieval.DenseRetriever(docs, retrieval.TransformerEmbedder())
            return retrieval.HybridRetriever(keyword, dense)


def telemetry_server(
    scenario_dir: Path,
    retrieval: Retrieval = Retrieval.NONE,
    corpus: Path = CORPUS,
    *,
    rollback: bool = False,
) -> MCPServer:
    """Served over stdio, where no gate of ours can run: the client is the only gate,
    so rollback is left out unless the caller says its client enforces one."""
    return build_telemetry_server(
        load_case(scenario_dir).store, make_retriever(retrieval, corpus), rollback=rollback
    )


def telemetry_http_app(scenarios_root: Path) -> Starlette:
    """Every scenario's read-only telemetry tools over streamable HTTP, one MCP endpoint
    per scenario at /scenarios/<dir>/mcp, plus /healthz. Stateless, so a replica that was
    scaled to zero answers the first request. Rollback and retrieval stay off: this is
    the public surface, and the fixtures are the only thing it can reach."""
    servers = {p.name: telemetry_server(p) for p in discover(scenarios_root)}
    apps = {
        name: s.streamable_http_app(stateless_http=True, json_response=True, host="0.0.0.0")
        for name, s in servers.items()
    }

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncGenerator[None]:
        # Mount does not run a sub-app's lifespan, and each session manager needs one.
        async with AsyncExitStack() as stack:
            for s in servers.values():
                await stack.enter_async_context(s.session_manager.run())
            yield

    async def healthz(request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "scenarios": sorted(servers)})

    return Starlette(
        routes=[
            Route("/healthz", healthz),
            *(Mount(f"/scenarios/{name}", app=a) for name, a in apps.items()),
        ],
        lifespan=lifespan,
    )


class Investigation(BaseModel):
    result: RunResult[Diagnosis]
    grade: Grade


class Mode(StrEnum):
    SINGLE = "single"  # one agent, every tool
    MULTI = "multi"  # orchestrator plus read-only workers


UNSUPPORTED = "{provider} has no multi-agent mode; it only speaks the single-agent tools."


SINGLE_AGENT_ONLY = {
    ProviderName.HEURISTIC,
    ProviderName.CLAUDE_CODE,
    ProviderName.RULES,
    ProviderName.OPENAI_COMPAT,
}


def supports(provider_name: str, mode: Mode) -> bool:
    """The heuristic only knows the single-agent tool protocol, and Claude Code
    runs its own loop, so neither can be an orchestrator here."""
    return mode is Mode.SINGLE or provider_name.split(":")[0] not in SINGLE_AGENT_ONLY


def worker_spend(events: EventLog, run_id: str) -> tuple[float, TokenUsage]:
    """Cost and tokens of every run this one started (workers), read from their logged
    outcomes. The shared budget already caps them; the grade has to count them too."""
    cost, usage = 0.0, TokenUsage()
    for child in events.children(run_id):
        for e in events.events(child.run_id):
            if e.kind == OUTCOME:
                cost += e.payload.get("cost_usd", 0.0)
                usage = usage + TokenUsage.model_validate(e.payload.get("usage") or {})
        sub_cost, sub_usage = worker_spend(events, child.run_id)
        cost, usage = cost + sub_cost, usage + sub_usage
    return cost, usage


def count_tool_calls(events: EventLog, run_id: str) -> int:
    """Tool calls in a run and every run it started (workers)."""
    own = sum(1 for e in events.events(run_id) if e.kind == TOOL_CALL)
    return own + sum(count_tool_calls(events, child.run_id) for child in events.children(run_id))


def _loop(provider: LLMProvider, events: EventLog, budget_usd: float, approve: bool) -> AgentLoop:
    return AgentLoop(
        provider=provider,
        events=events,
        budget=Budget(limit_usd=budget_usd, prices=PRICES),
        approval=StaticApproval(approve),
        tracer=_tracing.tracer,
    )


async def _investigate(
    case: Case,
    loop: AgentLoop,
    mode: Mode,
    retrieval: Retrieval = Retrieval.NONE,
    brief: str | None = None,
) -> RunResult[Diagnosis]:
    if not supports(loop.provider.name, mode):
        raise ValueError(UNSUPPORTED.format(provider=loop.provider.name))
    scenario = case.scenario
    async with telemetry_tools(case.store, make_retriever(retrieval)) as tools:
        if mode is Mode.SINGLE:
            spec, agent_tools = (
                investigator_spec(retrieval=retrieval != Retrieval.NONE),
                list(tools),
            )
        else:
            dispatcher = DispatchWorkers(loop, tools, scenario_id=scenario.id)
            spec, agent_tools = orchestrator_spec(), [*tools, dispatcher]
        if brief is not None:
            spec = replace(spec, system_prompt=brief)
        return await loop.run(spec, scenario.alert.render(), agent_tools, scenario_id=scenario.id)


async def _run(
    case: Case,
    engine: Engine,
    events: EventLog,
    budget_usd: float,
    mode: Mode,
    approve: bool,
    retrieval: Retrieval = Retrieval.NONE,
    brief: str | None = None,
) -> RunResult[Diagnosis]:
    if isinstance(engine, ClaudeCodeHarness):
        if not supports(engine.name, mode):
            raise ValueError(UNSUPPORTED.format(provider=engine.name))
        return await engine.investigate(
            case,
            events=events,
            approve=approve,
            budget_usd=budget_usd,
            retrieval=retrieval,
            corpus=CORPUS,
            brief=brief,
        )
    if isinstance(engine, RulesEngine | OpenAICompatEngine):
        if not supports(engine.name, mode):
            raise ValueError(UNSUPPORTED.format(provider=engine.name))
        return await engine.investigate(case, events=events)
    if isinstance(engine, LangGraphEngine):
        async with telemetry_tools(case.store, make_retriever(retrieval)) as tools:
            return await engine.investigate(
                case.scenario.alert.render(),
                list(tools),
                scenario_id=case.scenario.id,
                events=events,
                budget=Budget(limit_usd=budget_usd, prices=PRICES),
                approval=StaticApproval(approve),
                multi=mode is Mode.MULTI,
                retrieval=retrieval != Retrieval.NONE,
                brief=brief,
            )
    loop = _loop(engine, events, budget_usd, approve)
    return await _investigate(case, loop, mode, retrieval, brief)


async def investigate(
    case: Case,
    provider: Engine,
    *,
    events: EventLog,
    budget_usd: float,
    mode: Mode = Mode.SINGLE,
    approve: bool | None = None,
    retrieval: Retrieval = Retrieval.NONE,
    brief: str | None = None,
    strict_service: bool = False,
) -> Investigation:
    """`brief` replaces the investigator's instructions, for testing variants of them.
    `strict_service` grades the way every result before 2026-11-05 was graded."""
    allow = case.scenario.approval == "approve" if approve is None else approve
    result = await _run(case, provider, events, budget_usd, mode, allow, retrieval, brief)
    graded = grade(
        case,
        result,
        provider=provider.name,
        mode=mode.value,
        tool_calls=count_tool_calls(events, result.run_id),
        strict_service=strict_service,
        offered_tools=frozenset({SEARCH_POSTMORTEMS})
        if retrieval != Retrieval.NONE
        else frozenset(),
    )
    if mode is Mode.MULTI:
        cost, usage = worker_spend(events, result.run_id)
        graded = graded.model_copy(
            update={"cost_usd": round(result.cost_usd + cost, 6), "usage": result.usage + usage}
        )
    return Investigation(result=result, grade=graded)


async def run_suite(
    root: Path,
    make_provider: ProviderFactory,
    *,
    events: EventLog,
    budget_usd: float,
    mode: Mode = Mode.SINGLE,
    strict_service: bool = False,
) -> SuiteReport:
    grades: list[Grade] = []
    name = make_provider().name
    for path in discover(root):
        run = await investigate(
            load_case(path),
            make_provider(),
            events=events,
            budget_usd=budget_usd,
            mode=mode,
            strict_service=strict_service,
        )
        grades.append(run.grade)
    return SuiteReport(provider=name, mode=mode.value, grades=grades)


async def compare(
    root: Path,
    factories: list[ProviderFactory],
    modes: list[Mode],
    *,
    events: EventLog,
    budget_usd: float,
) -> tuple[list[SuiteReport], list[str]]:
    """Every provider in every mode it supports, on the same scenarios."""
    reports: list[SuiteReport] = []
    notes: list[str] = []
    for make in factories:
        name = make().name
        for mode in modes:
            if not supports(name, mode):
                notes.append(UNSUPPORTED.format(provider=name))
                continue
            reports.append(
                await run_suite(root, make, events=events, budget_usd=budget_usd, mode=mode)
            )
    return reports, notes


async def triage_ci(
    case: Case,
    provider: Engine,
    *,
    events: EventLog,
    budget_usd: float,
    mode: Mode = Mode.SINGLE,
) -> RunResult[Diagnosis]:
    """Investigate a real failed CI run. There is no ground truth, so nothing is graded,
    and the operator always denies: triage never changes anything."""
    return await _run(case, provider, events, budget_usd, mode, approve=False)


def load_ci_raw(raw_dir: Path) -> Case:
    """A previously recorded run, offline."""
    return case_from_raw(RawRun.load(raw_dir))


def fetch_ci_case(repo: str, run_id: int, record_to: Path | None = None) -> Case:
    """Read-only `gh` calls. With `record_to`, saves the raw responses and the derived
    fixtures as a scenario directory (add `truth` by hand to use it in evals)."""
    raw = GhCli().fetch(repo, run_id)
    case = case_from_raw(raw)
    if record_to is not None:
        out = record_to / case.scenario.id
        raw.save(out / "raw")
        write_case(case, out)
    return case


ROWS, ERRORS, SPEC = "rows.jsonl", "errors.jsonl", "spec.json"
EngineFactory = Callable[[SweepConfig], Engine]


def sweep_engine(config: SweepConfig) -> Engine:
    """Validates the names in a sweep file against the ones this build knows."""
    return provider_factory(
        ProviderName(config.provider), config.model, EffortLevel(config.effort)
    )()


def read_sweep(out: Path) -> tuple[list[Row], list[Row]]:
    """Finished rows, and errors not since retried successfully. A line cut short by a
    killed process is skipped; its run is simply done again on resume."""

    def load(name: str) -> list[Row]:
        path = out / name
        if not path.exists():
            return []
        loaded = []
        for line in path.read_text().splitlines():
            try:
                loaded.append(Row.model_validate_json(line))
            except ValueError:
                continue
        return loaded

    rows = load(ROWS)
    done = {(r.config, r.scenario_id, r.rep) for r in rows}
    return rows, [e for e in load(ERRORS) if (e.config, e.scenario_id, e.rep) not in done]


def read_results(source: str, *, strict_service: bool = False) -> list[RunRecord]:
    """A JSONL file with one run per line (case, passed, optional cost and error), or
    SWEEP_DIR:CONFIG for one configuration of a sweep results directory."""
    path = Path(source)
    if path.is_file():
        lines = path.read_text().splitlines()
        return [RunRecord.model_validate_json(line) for line in lines if line.strip()]
    folder, _, name = source.rpartition(":")
    if not folder or not (Path(folder) / SPEC).is_file():
        raise ValueError(f"{source}: not a JSONL file, and not SWEEP_DIR:CONFIG")
    spec = SweepSpec.model_validate_json((Path(folder) / SPEC).read_text())
    config = next((c for c in spec.configs if c.name == name), None)
    if config is None:
        known = ", ".join(c.name for c in spec.configs)
        raise ValueError(f"{source}: no config {name!r} in this sweep; it has {known}")
    rows, errors = read_sweep(Path(folder))
    tagged = [(r, is_error(config, r)) for r in rows] + [(e, True) for e in errors]
    return [
        RunRecord(
            case=r.scenario_id,
            passed=r.grade.passes(strict_service=strict_service),
            cost=r.grade.cost_usd,
            error=err,
            truth_class=r.grade.truth_class,
        )
        for r, err in tagged
        if r.config == name
    ]


def _start_sweep(spec: SweepSpec, out: Path) -> tuple[set[tuple[str, str, int]], dict[str, str]]:
    """Finished (config, scenario, rep) keys, and each config's replacement brief."""
    out.mkdir(parents=True, exist_ok=True)
    (out / SPEC).write_text(spec.model_dump_json(indent=2))
    briefs = {c.name: Path(c.brief).read_text() for c in spec.configs if c.brief}
    return {(r.config, r.scenario_id, r.rep) for r in read_sweep(out)[0]}, briefs


def _append(path: Path, line: str) -> None:
    with path.open("a") as f:
        f.write(line + "\n")


async def run_sweep(
    spec: SweepSpec,
    out: Path,
    *,
    make_engine: EngineFactory = sweep_engine,
    concurrency: int = 1,
) -> dict[str, int]:
    """Every (repeat, scenario, config) not already in rows.jsonl. Configs are interleaved
    within each scenario and repeat, so rate limits or time of day don't fall on one
    config. Errors go to errors.jsonl and are retried by the next call."""
    done, briefs = _start_sweep(spec, out)
    events = open_events(out / "runs.sqlite")
    paths = sweep_paths(spec)
    by_name = {c.name: c for c in spec.configs}
    todo = [
        (rep, path, config)
        for rep in range(spec.repeats)
        for path in paths
        for config in spec.configs
    ]
    gate, write = asyncio.Semaphore(concurrency), asyncio.Lock()
    counts = {"ran": 0, "skipped": 0, "crashed": 0}

    async def one(rep: int, path: Path, config: SweepConfig) -> None:
        case = load_case(path)
        if (config.name, case.scenario.id, rep) in done:
            counts["skipped"] += 1
            return
        async with gate:
            try:
                run = await investigate(
                    case,
                    make_engine(config),
                    events=events,
                    budget_usd=config.budget_usd,
                    mode=Mode(config.mode),
                    retrieval=config.retrieval,
                    brief=briefs.get(config.name),
                )
                graded = run.grade
            except Exception as e:
                # Recorded, not swallowed: a deterministic failure must show in the report
                # instead of being retried silently forever. Still retried next time.
                counts["crashed"] += 1
                note = f"crashed: {type(e).__name__}: {e}"
                graded = crash_grade(case.scenario.id, config.provider, config.mode, note)
        row = Row(config=config.name, scenario_id=case.scenario.id, rep=rep, grade=graded)
        target = out / (ERRORS if is_error(by_name[row.config], row) else ROWS)
        async with write:
            await asyncio.to_thread(_append, target, row.model_dump_json())
            counts["ran"] += 1

    await asyncio.gather(*(one(*t) for t in todo))
    return counts


def summarize_sweep(
    out: Path, *, strict_service: bool = False
) -> tuple[SweepSpec, list[ConfigSummary], list[Row]]:
    spec = SweepSpec.model_validate_json((out / SPEC).read_text())
    rows, errors = read_sweep(out)
    summaries = [
        summarize(
            c,
            [r for r in rows if r.config == c.name],
            [r for r in errors if r.config == c.name],
            k=spec.repeats,
            strict_service=strict_service,
        )
        for c in spec.configs
    ]
    return spec, frontier(summaries), rows


def sweep_paths(spec: SweepSpec) -> list[Path]:
    paths = [p for p in discover(Path(spec.scenarios)) if spec.selects(p.name)]
    if missing := sorted(set(spec.scenario_ids + spec.held_out) - {p.name for p in paths}):
        raise ValueError(f"{spec.name}: scenarios not found: {', '.join(missing)}")
    return paths


def plan_sweep(spec: SweepSpec, out: Path) -> tuple[int, int]:
    """(runs planned, runs already done) without starting anything."""
    total = spec.repeats * len(sweep_paths(spec)) * len(spec.configs)
    return total, len(read_sweep(out)[0])


def write_sweep_report(out: Path, *, strict_service: bool = False) -> str:
    spec, summaries, rows = summarize_sweep(out, strict_service=strict_service)
    md = report_markdown(spec, summaries, rows, strict_service=strict_service)
    (out / "report.md").write_text(md)
    (out / "report.svg").write_text(report_svg(spec, summaries))
    (out / "summary.json").write_text(
        "[" + ",\n".join(s.model_dump_json() for s in summaries) + "]\n"
    )
    return md


QueryKind = Literal["alert", "alert+log"]


def retrieval_queries(scenarios: Path, kind: QueryKind) -> dict[str, str]:
    """What an investigator could search with: the alert alone, or the alert plus the
    first error line from the paging service (one look at the logs)."""
    queries = {}
    for path in discover(scenarios):
        case = load_case(path)
        alert = case.scenario.alert
        text = f"{alert.service}: {alert.summary}"
        if kind == "alert+log":
            errors = case.store.query_logs(alert.service, "error", None, None, None, 1)
            text += " " + (errors[0].message if errors else "")
        queries[case.scenario.id] = text
    return queries


def retrieval_eval(
    mode: Retrieval, scenarios: Path, corpus: Path = CORPUS, query: QueryKind = "alert"
) -> RetrievalReport:
    started = time.perf_counter()
    retriever = make_retriever(mode, corpus)
    index_ms = (time.perf_counter() - started) * 1000
    if retriever is None:
        raise ValueError("retrieval mode 'none' has nothing to evaluate")
    qrels = load_qrels(corpus)
    return evaluate(retriever, retrieval_queries(scenarios, query), qrels, index_ms=index_ms)


def join_runs(
    rows: list[Row], outcomes: list[tuple[RunInfo, dict[str, Any]]]
) -> dict[int, dict[str, Any]]:
    """Row index -> the logged outcome of the run that produced it. A row carries no run
    id, so it is matched on scenario and provider (the engine name the grade records)
    and then on cost, wall time and step count, which the grade copies from the outcome.
    Each run matches at most one row; a row with no single match is an error."""
    by_key: dict[tuple[str, str], list[tuple[str, dict[str, Any]]]] = {}
    for info, payload in outcomes:
        by_key.setdefault((info.scenario_id, info.provider), []).append((info.run_id, payload))
    used: set[str] = set()
    out: dict[int, dict[str, Any]] = {}
    for i, row in enumerate(rows):
        g = row.grade
        found = [
            (run_id, p)
            for run_id, p in by_key.get((row.scenario_id, g.provider), [])
            if run_id not in used
            and p["cost_usd"] == g.cost_usd
            and p["wall_ms"] == g.wall_ms
            and p["steps"] == g.steps
        ]
        if len(found) != 1:
            raise ValueError(
                f"{row.config} {row.scenario_id} rep {row.rep}: {len(found)} logged runs match"
            )
        used.add(found[0][0])
        out[i] = found[0][1]
    return out


class LadderReplay(BaseModel):
    replay: Replay
    lints: list[LintRow]  # every scored answer of the two models
    lints_after_rules: list[LintRow]  # answers on runs the rules abstained on
    rules: list[tuple[str, str, bool]]  # (case, rule or "abstain", passed)


async def ladder_replay(sweep_dir: Path, cheap: str, strong: str) -> LadderReplay:
    """Replays a finished sweep as a ladder. Reads rows.jsonl and runs.sqlite read-only
    and writes nothing; the rules run in memory on the sweep's scenarios."""
    spec = SweepSpec.model_validate_json((sweep_dir / SPEC).read_text())
    configs = {c.name: c for c in spec.configs}
    for name in (cheap, strong):
        if name not in configs:
            raise ValueError(f"no config {name!r} in this sweep; it has {', '.join(configs)}")
        if configs[name].mode != Mode.SINGLE:
            raise ValueError(f"{name}: the replay reads single-agent runs only")
    rows = [
        r for r in read_sweep(sweep_dir)[0]
        if r.config in (cheap, strong) and not is_error(configs[r.config], r)
    ]  # fmt: skip
    joined = join_runs(rows, read_outcomes(sweep_dir / "runs.sqlite"))
    cases: dict[str, Case] = {}
    rules: dict[str, Attempt] = {}
    rule_answers: dict[str, Diagnosis | None] = {}
    rule_table: list[tuple[str, str, bool]] = []
    classes: dict[str, TruthClass | None] = {}
    for path in sweep_paths(spec):
        case = load_case(path)
        sid = case.scenario.id
        run = await investigate(case, RulesEngine(), events=open_events(), budget_usd=0.0)
        cases[sid], rule_answers[sid] = case, run.result.answer
        classes[sid] = run.grade.truth_class
        answered = run.result.outcome is Outcome.ANSWERED
        rules[sid] = Attempt(passed=run.grade.passed, cost=0.0, answered=answered)
        rule = triage_rule(run.result.answer.summary) if run.result.answer else None
        rule_table.append((sid, rule or "abstain", run.grade.passed))
    attempts: dict[str, dict[tuple[str, int], Attempt]] = {cheap: {}, strong: {}}
    for i, row in enumerate(rows):
        payload = joined[i]
        answer = Diagnosis.model_validate(payload["answer"]) if payload.get("answer") else None
        calls = [ToolCall.model_validate(c) for c in payload.get("tool_calls", [])]
        case = cases.get(row.scenario_id)
        if case is None:
            continue
        attempts[row.config][(row.scenario_id, row.rep)] = Attempt(
            passed=row.grade.passes(),
            cost=row.grade.cost_usd,
            answered=row.grade.outcome is Outcome.ANSWERED,
            flags=flags(case.store, answer, calls, rule_answers[row.scenario_id]),
        )
    result = replay(cheap, strong, classes, rules, attempts[cheap], attempts[strong], spec.repeats)
    kept = {(s.case, s.rep) for s in result.steps}

    def table(only_abstained: bool) -> list[LintRow]:
        out: list[LintRow] = []
        for name in (cheap, strong):
            answers = [
                (a.passed, a.flags)
                for key, a in attempts[name].items()
                if key in kept and a.answered
                and not (only_abstained and rules[key[0]].answered)
            ]  # fmt: skip
            out += lint_rows(name, answers)
        return out

    return LadderReplay(
        replay=result, lints=table(False), lints_after_rules=table(True), rules=rule_table
    )


class MonitorPass(BaseModel):
    breaks: int  # breaks found in the listing window
    sampled: int
    triaged: int
    labelled: int
    skipped: dict[str, int]  # reason -> count, for breaks that could not be read


async def monitor_pass(
    repo: str,
    ledger: Path,
    provider: Engine,
    *,
    since: str,
    now: datetime,
    sample: float = 1.0,
    max_new: int = 50,
    budget_usd: float = 0.5,
    gh: GhCli | None = None,
    events: EventLog | None = None,
    raw_dir: Path | None = None,
) -> MonitorPass:
    """One pass of the online monitor over a repository: triage sampled new breaks, label
    the sampled verdicts whose break has resolved, append both to the ledger. Read-only
    against GitHub; the only writes are the ledger and, with `raw_dir`, each triaged run
    as it was read, so a reviewed case can be promoted after GitHub expires the log."""
    gh = gh or GhCli()
    events = events or open_events()
    branch = mg.default_branch(gh, repo)
    found = mg.breaks(mg.list_runs(gh, repo, since), branch)
    verdicts, labels = ledger_io.read(ledger)
    triaged = {(v.repo, v.run_id) for v in verdicts if v.provider == provider.name}
    labelled = {(lab.repo, lab.run_id) for lab in labels}
    rows: list[LiveVerdict | LiveLabel] = []
    skipped: dict[str, int] = {}
    n_sampled = n_triaged = n_labelled = 0
    for b in found:
        if not sampled(repo, b.run_id, sample):
            continue
        n_sampled += 1
        k = (repo, b.run_id)
        need_triage = k not in triaged and n_triaged < max_new
        need_label = k not in labelled and b.fixed is not None and (need_triage or k in triaged)
        if not (need_triage or need_label):
            continue
        raw = mg.fetch(gh, repo, b, branch)
        if isinstance(raw, str):
            skipped[raw] = skipped.get(raw, 0) + 1
            if k in triaged and need_label:
                rows.append(
                    LiveLabel(
                        repo=repo, run_id=b.run_id, labelled_at=now, truth_class=None, reason=raw
                    )
                )
                n_labelled += 1
            continue
        if need_triage:
            case = case_from_raw(raw)
            if raw_dir is not None:
                ledger_io.save_raw(raw_dir, repo, b.run_id, raw)
            result = await triage_ci(case, provider, events=events, budget_usd=budget_usd)
            answer = result.answer
            rule = None
            if answer is not None and not isinstance(provider, RulesEngine):
                rule = (await RulesEngine().investigate(case, events=events)).answer
            deploy_ids = {d.id for d in case.store.deploys}

            def blamed(a: Diagnosis | None, ids: set[str] = deploy_ids) -> str | None:
                return next((e for e in (a.evidence if a else []) if e in ids), None)

            rows.append(
                LiveVerdict(
                    repo=repo,
                    run_id=b.run_id,
                    provider=provider.name,
                    run_url=b.red.get("html_url", ""),
                    failed_at=datetime.fromisoformat(b.red["created_at"]),
                    triaged_at=now,
                    outcome=result.outcome.value,
                    truth_class=category_class(answer.category) if answer else None,
                    commit=blamed(answer),
                    rule=triage_rule(answer.summary) if answer else None,
                    flags=flags(case.store, answer, result.tool_calls, rule),
                    cost_usd=result.cost_usd,
                    rules_class=category_class(rule.category) if rule else None,
                    rules_commit=blamed(rule) if rule else None,
                )
            )
            n_triaged += 1
        if need_label:
            resolved = mg.resolve(gh, repo, b, raw)
            if resolved is not None:
                rows.append(
                    LiveLabel(
                        repo=repo,
                        run_id=b.run_id,
                        labelled_at=now,
                        truth_class=resolved.truth_class,
                        commit=resolved.commit,
                        category=resolved.category,
                        reason=resolved.reason,
                    )
                )
                n_labelled += 1
    ledger_io.append(ledger, rows)
    return MonitorPass(
        breaks=len(found),
        sampled=n_sampled,
        triaged=n_triaged,
        labelled=n_labelled,
        skipped=skipped,
    )


def monitor_report(
    ledger: Path, *, provider: str, now: datetime, **thresholds: Any
) -> MonitorReport:
    verdicts, labels = ledger_io.read(ledger)
    return evaluate_monitor(join(verdicts, labels, provider), provider=provider, now=now,
                            **thresholds)  # fmt: skip


# --- The flywheel (docs/flywheel.md) --------------------------------------------------------

BENCH_CI = Path("benchmarks/ci")
CANDIDATES = BENCH_CI / bv.CANDIDATES
EVIDENCE_LINES = 5  # error-level log lines a not_change truth cites, as the miner does


def monitor_queue(
    ledger: Path, *, correct_rate: float = 0.1, rules_provider: str = "rules"
) -> list[QueueItem]:
    verdicts, labels = ledger_io.read(ledger)
    return review_queue(
        verdicts,
        labels,
        ledger_io.read_reviews(ledger),
        correct_rate=correct_rate,
        rules_provider=rules_provider,
    )


class Promoted(BaseModel):
    case_id: str
    repo: str
    run_id: int
    verdict: ReviewVerdict
    truth: ReviewedTruth | None  # None: recorded, not promoted (an uncertain review)
    scenario: str | None  # the scenario directory written, if any
    csv: str


def case_id_for(repo: str, run_id: int) -> str:
    """As benchmarks/ci names its cases: ci-<repository name>-<run id>."""
    return f"ci-{repo.rsplit('/', 1)[-1]}-{run_id}"


def _benchmark_case(repo: str, run_id: int, raw: RawRun, truth: ReviewedTruth) -> Case | str:
    """The reviewed case in the frozen benchmark's form, or why it cannot be built."""
    case = case_from_raw(raw)
    spans = list(case.store.spans)
    root = next((sp for sp in spans if sp.parent_id is None), None)
    if root is not None and root.status != "error":
        # GitHub can rewrite a first attempt's conclusion once a re-run passes; the root span
        # would then give the re-run away (scripts/freeze_ci_benchmark.repaired_traces).
        if any(sp.status == "error" for sp in spans if sp.parent_id == root.span_id):
            spans = [
                sp.model_copy(update={"status": "error"}) if sp is root else sp for sp in spans
            ]
    if truth.truth_class == "change":
        commit = truth.commit or ""
        ids = [
            d.id for d in case.store.deploys if commit.startswith(d.id) or d.id.startswith(commit)
        ]
        if len(commit) < 7 or len(ids) != 1:
            return f"commit {commit[:10]} is not exactly one commit under test of this run"
        evidence = ids
    else:
        evidence = [log.id for log in case.store.logs if log.level == "error"][:EVIDENCE_LINES]
        if not evidence:
            return "no error log line to cite for a commit-free cause"
    scenario = case.scenario.model_copy(
        update={
            "id": case_id_for(repo, run_id),
            "truth": GroundTruth.model_validate(
                {
                    "category": truth.category,
                    "service": repo.rsplit("/", 1)[-1],
                    "required_evidence_any": evidence,
                    "grading": "class",
                }
            ),
        }
    )
    st = case.store
    store = TelemetryStore(logs=st.logs, metrics=st.metrics, spans=spans, deploys=st.deploys)
    return Case(scenario=scenario, store=store)


def monitor_promote(
    ledger: Path,
    run_id: int,
    *,
    verdict: ReviewVerdict,
    note: str,
    now: datetime,
    repo: str | None = None,
    raw_dir: Path | None = None,
    candidates: Path = CANDIDATES,
    truth_class: TruthClass | None = None,
    category: str | None = None,
    commit: str | None = None,
) -> Promoted:
    """Record a person's review of the automatic label for one run, and promote the case
    with the reviewed truth to `candidates`. Nothing is written when the review cannot be
    turned into a case: the error says why. An uncertain review is recorded in the ledger
    and the candidates CSV, and no scenario is written."""
    if not note.strip():
        raise ValueError("a review needs a note: say what you checked")
    verdicts, labels = ledger_io.read(ledger)
    repos = sorted({v.repo for v in verdicts if v.run_id == run_id and repo in (None, v.repo)})
    if not repos:
        raise ValueError(f"run {run_id} has no verdict in {ledger}")
    if len(repos) > 1:
        raise ValueError(
            f"run {run_id} is in several repositories ({', '.join(repos)}): pass --repo"
        )
    repo = repos[0]
    label = next(
        (lab for lab in reversed(labels) if lab.repo == repo and lab.run_id == run_id), None
    )
    review = LiveReview(
        repo=repo,
        run_id=run_id,
        reviewed_at=now,
        verdict=verdict,
        note=note.strip(),
        truth_class=truth_class,
        category=category,
        commit=commit,
    )
    cid = case_id_for(repo, run_id)
    csv_path = candidates / "verdicts.csv"
    row = {
        "case_id": cid, "repo": repo, "round": "monitor", "verdict": verdict, "duplicate_of": "",
        "table_class": "", "table_category": "", "table_commit": "", "label_source": "rule",
        "note": review.note,
    }  # fmt: skip
    truth = reviewed_truth(review, label)
    if isinstance(truth, str):
        if verdict != "uncertain":
            raise ValueError(truth)
        if label is not None and label.truth_class is not None:
            row["table_class"], row["table_commit"] = label.truth_class, (label.commit or "")[:10]
        bv.append_row(csv_path, row)
        ledger_io.append(ledger, [review])
        return Promoted(
            case_id=cid, repo=repo, run_id=run_id, verdict=verdict, truth=None, scenario=None,
            csv=str(csv_path),
        )  # fmt: skip
    raw_dir = raw_dir or ledger.parent / "raw"
    raw = ledger_io.load_raw(raw_dir, repo, run_id)
    if raw is None:
        raise ValueError(
            f"no saved run for {repo}#{run_id} under {raw_dir}: "
            "`rootcause monitor run --raw-dir` keeps each triaged run for promotion"
        )
    case = _benchmark_case(repo, run_id, raw, truth)
    if isinstance(case, str):
        raise ValueError(case)
    out = bv.write_candidate(candidates, case, raw)
    row |= {
        "table_class": truth.truth_class,
        "table_category": truth.category,
        "table_commit": (truth.commit or "")[:10],
        "label_source": truth.label_source,
    }
    bv.append_row(csv_path, row)
    ledger_io.append(ledger, [review])
    return Promoted(
        case_id=cid, repo=repo, run_id=run_id, verdict=verdict, truth=truth, scenario=str(out),
        csv=str(csv_path),
    )  # fmt: skip


def grader_check_dir(scenarios: Path) -> GraderCheck:
    """Mutation-test the class grader on every case under `scenarios`."""
    return check_grader([load_case(p) for p in discover(scenarios)])


# --- Offline-online agreement (docs/agreement.md) ----------------------------------------


def read_offline(source: str, bench: Path = BENCH_CI) -> OfflineScore:
    """SWEEP_DIR:CONFIG[=PROVIDER]. PROVIDER is the name the monitor ledger records for this
    configuration (`rules`, `claude-code:MODEL:EFFORT`); it defaults to CONFIG. The version
    is the first frozen version that holds every case the sweep scored."""
    folder, _, tail = source.rpartition(":")
    config, _, provider = tail.partition("=")
    records = read_results(f"{folder}:{config}")
    runs: dict[str, list[bool]] = {}
    for r in records:
        if not r.error:
            runs.setdefault(r.case, []).append(r.passed)
    version = bv.version_of(bench, runs)
    return offline_score(config, provider or config, version, f"{folder}:{config}", runs)


def agreement_report(
    ledger: Path,
    offline: list[str],
    *,
    now: datetime,
    bench: Path = BENCH_CI,
    frozen: dict[int, datetime] | None = None,
    **params: Any,
) -> AgreementReport:
    """Read the ledger and the sweeps, date each version, and compare. A version with no
    date in `frozen` takes the commit date of its manifest."""
    scores = [read_offline(s, bench) for s in offline]
    dates = dict(frozen or {})
    for v in sorted({s.version for s in scores} - set(dates)):
        dates[v] = bv.frozen_at(bench, v)
    verdicts, labels = ledger_io.read(ledger)
    live = live_outcomes(verdicts, labels, ledger_io.read_reviews(ledger))
    return evaluate_agreement(live, scores, dates, now=now, **params)
