"""Composition root: the one module that wires adapters to the application.

Interfaces (CLI, MCP server) call these functions and never construct adapters
themselves, so each wiring decision is made in one place.
"""

import asyncio
import hashlib
import json
import os
import random
import subprocess
import time
from collections.abc import AsyncGenerator, Callable, Iterable, Mapping, Sequence
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from functools import cache, partial
from importlib import metadata
from pathlib import Path
from typing import Any, Literal

import anthropic
from mcp.server import MCPServer
from pydantic import BaseModel
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from rootcause.adapters import anthropic_provider, heuristic, rca_benchmarks
from rootcause.adapters import monitor_github as mg
from rootcause.adapters import monitor_ledger as ledger_io
from rootcause.adapters import rules as rules_engine
from rootcause.adapters.aws import DynamoQuota, MemoryQuota, load_secrets
from rootcause.adapters.ci_history import fetch_history
from rootcause.adapters.claude_code import ClaudeCodeHarness
from rootcause.adapters.claude_code_completion import ClaudeCodeCompletion, CompletionError
from rootcause.adapters.corpus import load_corpus, load_qrels
from rootcause.adapters.eval_logs import read_eval_log
from rootcause.adapters.fixtures import (
    SCENARIO_FILE,
    deploy_ids,
    discover,
    load_case,
    load_scenario,
    write_case,
)
from rootcause.adapters.fixtures import (
    load_brief_loop as load_brief_loop,  # re-exported: the CLI may not import adapters
)
from rootcause.adapters.fixtures import (
    load_sweep_spec as load_sweep_spec,
)
from rootcause.adapters.github_actions import GhCli, RawRun, case_from_raw
from rootcause.adapters.langgraph_engine import LangGraphEngine
from rootcause.adapters.mcp_telemetry import build_telemetry_server, telemetry_tools
from rootcause.adapters.openai_compat import OpenAICompatEngine, setup_error
from rootcause.adapters.rules import RulesEngine
from rootcause.adapters.sqlite_events import SqliteEventLog, read_outcomes
from rootcause.application import brief_loop as brief_loop_rules
from rootcause.application import conformal, evals
from rootcause.application import ladder as ladder_rules
from rootcause.application import triage as triage_rules
from rootcause.application.agent import AgentLoop, RunResult, TokenUsage
from rootcause.application.approval import PromptApproval, StaticApproval
from rootcause.application.brief_loop import (
    BriefLoopSpec,
    Failure,
    LoopResult,
    Propose,
    Round,
    apply_edit,
    ask_for_edit,
    blind_pairs,
    decide,
    failed_check,
    final_verdict,
    leaked,
    pairs_markdown,
    proposal_prompt,
    propose_prune,
    step,
)
from rootcause.application.brief_loop import Edit as BriefEdit
from rootcause.application.brief_loop import Side as BriefSide
from rootcause.application.brief_loop import replay as replay_edits
from rootcause.application.budget import Budget
from rootcause.application.canary import CanaryRow
from rootcause.application.canary import check as canary_check
from rootcause.application.ci_brief import CITE_BRIEF
from rootcause.application.diff import RunRecord
from rootcause.application.evals import Grade, SuiteReport, crash_grade, grade
from rootcause.application.executor import ToolCall
from rootcause.application.freeze import (
    DEV_SHARE,
    SPLIT_SEED,
    FrozenCase,
    Manifest,
    Unreadable,
)
from rootcause.application.freeze import pick as pick_frozen
from rootcause.application.investigator import SEARCH_POSTMORTEMS, investigator_spec
from rootcause.application.ladder import Attempt, Replay, escalation, replay
from rootcause.application.lints import LintRow, flags, lint_rows
from rootcause.application.loop import (
    GateReading,
    Proposal,
    RuleLifecycle,
    flip_states,
    gate,
)
from rootcause.application.monitor import (
    LEDGER_SCHEMA,
    LiveLabel,
    LiveVerdict,
    MonitorReport,
    RuleFinding,
    Scored,
    Stamp,
    join,
    sampled,
)
from rootcause.application.monitor import evaluate as evaluate_monitor
from rootcause.application.orchestrator import DispatchWorkers, orchestrator_spec
from rootcause.application.ports import (
    ApprovalPolicy,
    EventLog,
    LLMProvider,
    Retriever,
    RunInfo,
    Tracer,
)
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
from rootcause.application.triage import ALL_ANSWER, STATES, State, failing_lines, fired_rule
from rootcause.application.triage import rule_of as triage_rule
from rootcause.domain.answers import Diagnosis, Outcome
from rootcause.domain.scenario import (
    Case,
    Category,
    GroundTruth,
    Scenario,
    TruthClass,
    category_class,
)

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
    LADDER = "ladder"  # rules, then a cheap model, then a strong one on a lint; Claude Code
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
class LadderEngine:
    """The triage ladder, live: the rules answer when one fires; otherwise the cheap model
    answers with the cite brief; the strong model answers instead when a ladder lint
    (application/ladder.ESCALATE) flags the cheap answer, or the cheap run gave none.
    The same escalation rule as the 2026-11-23 replay, with real calls in place of
    logged runs."""

    def __init__(
        self,
        cheap: ClaudeCodeHarness | LLMProvider,
        strong: ClaudeCodeHarness | LLMProvider,
        brief: str = CITE_BRIEF,
    ) -> None:
        self.cheap, self.strong, self.brief = cheap, strong, brief
        self.name = f"ladder:{_engine_model(cheap)}>{_engine_model(strong)}"


def _engine_model(engine: object) -> str:
    return str(getattr(engine, "model", getattr(engine, "name", "?")))


openai_setup_error = setup_error  # for the CLI, which reaches adapters only through here

Engine = (
    LLMProvider
    | ClaudeCodeHarness
    | LangGraphEngine
    | RulesEngine
    | OpenAICompatEngine
    | LadderEngine
)
ProviderFactory = Callable[[], Engine]


def provider_factory(
    name: ProviderName,
    model: str,
    effort: EffortLevel,
    cheap_model: str = "claude-haiku-5-5",
    explain: bool = False,
) -> ProviderFactory:
    """`model` is the model; for the ladder it is the strong rung and `cheap_model` the
    cheap one. `explain` asks openai-compat for cited lines and a sentence: for a person's
    own triage, never for a graded run."""

    def make() -> Engine:
        if name is ProviderName.LADDER:
            return LadderEngine(
                ClaudeCodeHarness(model=cheap_model, effort=effort.value, tracer=_tracing.tracer),
                ClaudeCodeHarness(model=model, effort=effort.value, tracer=_tracing.tracer),
            )
        if name is ProviderName.HEURISTIC:
            return heuristic.HeuristicProvider()
        if name is ProviderName.RULES:
            return RulesEngine()
        if name is ProviderName.OPENAI_COMPAT:
            return OpenAICompatEngine(model, explain=explain)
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
    # ".." is spelled like a child of the root (its own name, the root as parent) and is not.
    if scenario_id == ".." or path.name != scenario_id or path.parent != root:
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


def _loop(
    provider: LLMProvider, events: EventLog, budget_usd: float, approval: ApprovalPolicy
) -> AgentLoop:
    return AgentLoop(
        provider=provider,
        events=events,
        budget=Budget(limit_usd=budget_usd, prices=PRICES),
        approval=approval,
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
    person: PromptApproval | None = None,
) -> RunResult[Diagnosis]:
    """`person` asks about each gated call instead of the fixed `approve` answer."""
    if person and isinstance(engine, LadderEngine | ClaudeCodeHarness):
        raise ValueError(f"{engine.name} runs its own loop: a person cannot be asked there")
    if isinstance(engine, LadderEngine):
        if mode is not Mode.SINGLE or approve:
            raise ValueError("the ladder triages CI failures: single mode, never approving")
        return (await ladder_triage(case, engine, events=events, budget_usd=budget_usd)).result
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
                approval=person or StaticApproval(approve),
                multi=mode is Mode.MULTI,
                retrieval=retrieval != Retrieval.NONE,
                brief=brief,
            )
    loop = _loop(engine, events, budget_usd, person or StaticApproval(approve))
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
    ask: bool = False,
) -> Investigation:
    """`brief` replaces the investigator's instructions, for testing variants of them.
    `strict_service` grades the way every result before 2026-11-05 was graded."""
    allow = case.scenario.approval == "approve" if approve is None else approve
    person = PromptApproval() if ask else None
    result = await _run(case, provider, events, budget_usd, mode, allow, retrieval, brief, person)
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


async def resume_investigation(
    events: EventLog,
    run_id: str,
    scenarios: Path,
    provider: Engine,
    *,
    budget_usd: float,
    approve: bool | None = None,
    retrieval: Retrieval = Retrieval.NONE,
) -> Investigation:
    """Finish a crashed single-agent run from its log. The log records neither the
    retrieval setting nor the approval policy, so the caller passes them again; the
    scenario and the agent come from the run's own row."""
    info = events.run_info(run_id)
    if info.agent != "investigator" or info.parent_run_id:
        raise ValueError(f"run {run_id} is a {info.agent!r}; only single-agent runs resume here")
    if isinstance(
        provider,
        LadderEngine | ClaudeCodeHarness | LangGraphEngine | RulesEngine | OpenAICompatEngine,
    ):
        raise ValueError(f"{provider.name} runs its own loop and has no event log to resume from")
    case = find_case(scenarios, info.scenario_id)
    if case is None:
        raise ValueError(f"scenario {info.scenario_id!r} not found under {scenarios}")
    allow = case.scenario.approval == "approve" if approve is None else approve
    loop = _loop(provider, events, budget_usd, StaticApproval(allow))
    spec = investigator_spec(retrieval=retrieval != Retrieval.NONE)
    async with telemetry_tools(case.store, make_retriever(retrieval)) as tools:
        result = await loop.resume(run_id, spec, list(tools))
    graded = grade(
        case,
        result,
        provider=provider.name,
        mode=Mode.SINGLE.value,
        tool_calls=count_tool_calls(events, run_id),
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
    loaders = [(path.name, partial(load_case, path)) for path in discover(root)]
    return await run_cases(
        loaders,
        make_provider,
        events=events,
        budget_usd=budget_usd,
        mode=mode,
        strict_service=strict_service,
    )


async def run_cases(
    loaders: Iterable[tuple[str, Callable[[], Case]]],
    make_provider: ProviderFactory,
    *,
    events: EventLog,
    budget_usd: float,
    mode: Mode = Mode.SINGLE,
    strict_service: bool = False,
    isolate: bool = False,
) -> SuiteReport:
    """One investigation per (case id, loader), each case loaded only when its turn comes:
    an external benchmark case holds a window of real telemetry. With `isolate`, a case
    that fails to load or run is graded as a harness error and the run goes on; the repo's
    own suite leaves it off, so a broken scenario fails loudly."""
    grades: list[Grade] = []
    name = make_provider().name
    for case_id, load in loaders:
        try:
            run = await investigate(
                load(),
                make_provider(),
                events=events,
                budget_usd=budget_usd,
                mode=mode,
                strict_service=strict_service,
            )
        except Exception as e:
            if not isolate:
                raise
            grades.append(crash_grade(case_id, name, mode.value, f"{type(e).__name__}: {e}"))
            continue
        grades.append(run.grade)
    return SuiteReport(provider=name, mode=mode.value, grades=grades)


# Re-exported: the CLI may not import adapters.
rescore_openrca = rca_benchmarks.rescore_openrca


class Benchmark(StrEnum):
    """Public root-cause benchmarks with their own labels and scoring
    (docs/external-rca-benchmarks.md)."""

    OPENRCA = "openrca"
    RCAEVAL = "rcaeval"


def external_case_ids(
    benchmark: Benchmark,
    data: Path,
    *,
    cases: list[str] | None = None,
    sample: int | None = None,
    seed: int = 0,
) -> tuple[list[str], dict[str, Callable[[], Case]]]:
    """The case ids to run, in order, and a loader for each. `cases` names them; `sample`
    draws that many from all ids (sorted first, so the draw depends only on the seed)."""
    find = (
        rca_benchmarks.openrca_cases
        if benchmark is Benchmark.OPENRCA
        else rca_benchmarks.rcaeval_cases
    )
    loaders = find(data)
    if not loaders:
        raise ValueError(f"no {benchmark.value} cases under {data}")
    ids = sorted(loaders)
    if cases:
        if unknown := [c for c in cases if c not in loaders]:
            raise ValueError(f"unknown case id(s): {', '.join(unknown)}")
        ids = cases
    if sample is not None:
        ids = sorted(random.Random(seed).sample(ids, sample))
    return ids, loaders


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


class LadderStep(BaseModel):
    """One live ladder triage: the answer that stands, the rung that gave it, why the
    cheap answer was escalated, and what each rung cost."""

    result: RunResult[Diagnosis]
    rung: Literal["rules", "cheap", "strong"]
    triggers: list[str] = []
    rung_costs: dict[str, float] = {}
    rung_models: dict[str, list[str]] = {}  # model ids each model rung's responses reported


async def ladder_triage(
    case: Case, ladder: LadderEngine, *, events: EventLog, budget_usd: float
) -> LadderStep:
    """`budget_usd` caps the two model rungs together: the strong rung gets what the
    cheap rung left."""
    rules = await RulesEngine().investigate(case, events=events)
    if rules.answer is not None:
        return LadderStep(result=rules, rung="rules", rung_costs={"rules": 0.0})
    cheap = await _run(
        case, ladder.cheap, events, budget_usd, Mode.SINGLE, approve=False, brief=ladder.brief
    )
    cheap_flags = flags(case.store, cheap.answer, cheap.tool_calls, None)
    triggers = escalation(
        Attempt(
            passed=False,
            cost=cheap.cost_usd,
            answered=cheap.answer is not None,
            flags=cheap_flags,
        )
    )
    costs = {"rules": 0.0, "cheap": round(cheap.cost_usd, 6)}
    left = budget_usd - cheap.cost_usd
    # Deviation D1 (docs/monitor-live-prereg.md): with no commit under test, no answer can
    # name one, so the commit lint always fires and the strong rung cannot fix it.
    no_commits = not case.store.list_deploys()
    if not triggers or left <= 0 or no_commits:
        note = (
            ""
            if not triggers
            else "escalation skipped: no commit under test"
            if no_commits
            else "escalation skipped: budget spent by the cheap rung"
        )
        result = cheap if not note else cheap.model_copy(update={"note": note})
        return LadderStep(
            result=result, rung="cheap", triggers=triggers, rung_costs=costs,
            rung_models={"cheap": cheap.models},
        )  # fmt: skip
    strong = await _run(
        case, ladder.strong, events, left, Mode.SINGLE, approve=False, brief=ladder.brief
    )
    costs["strong"] = round(strong.cost_usd, 6)
    combined = strong.model_copy(
        update={
            "cost_usd": round(cheap.cost_usd + strong.cost_usd, 6),
            "wall_ms": cheap.wall_ms + strong.wall_ms,
            "models": list(dict.fromkeys([*cheap.models, *strong.models])),
        }
    )
    return LadderStep(
        result=combined, rung="strong", triggers=triggers, rung_costs=costs,
        rung_models={"cheap": cheap.models, "strong": strong.models},
    )  # fmt: skip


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


# These read a fixed prompt or fixed rules, so they would never see a diff or a past run.
NO_TOOLS = frozenset({ProviderName.HEURISTIC, ProviderName.RULES, ProviderName.OPENAI_COMPAT})


def fetch_ci_case(
    repo: str,
    run_id: int,
    record_to: Path | None = None,
    *,
    context: bool = False,
    gh: GhCli | None = None,
) -> Case:
    """Read-only `gh` calls. With `record_to`, saves the raw responses and the derived
    fixtures as a scenario directory (add `truth` by hand to use it in evals). `context`
    adds the commits' patches and the workflow's earlier runs, and the tools that read them."""
    gh = gh or GhCli()
    raw = gh.fetch(repo, run_id, patches=context)
    if context:
        raw = replace(raw, history=fetch_history(gh, repo, raw))
    case = case_from_raw(raw)
    if record_to is not None:
        out = record_to / case.scenario.id
        raw.save(out / "raw")
        write_case(case, out)
    return case


class TriageRefused(Exception):
    """Why the web demo will not triage a run, in words for the visitor."""


class WebSettings:
    """The demo's limits. The worst model spend in a day is model_per_day x model_budget_usd,
    plus at most one turn: the budget is checked between turns."""

    def __init__(self, env: Mapping[str, str], quota: MemoryQuota | DynamoQuota) -> None:
        def number(name: str, default: float) -> float:
            return float(env.get(f"ROOTCAUSE_{name}", default))

        self.quota = quota
        self.per_ip_hour = int(number("PER_IP_HOUR", 10))
        self.per_day = int(number("PER_DAY", 300))
        self.model_per_day = int(number("MODEL_PER_DAY", 40))
        self.model_budget_usd = number("MODEL_BUDGET_USD", 0.05)
        self.model = env.get("ROOTCAUSE_MODEL", "claude-haiku-5-5")
        self.has_model_key = bool(env.get("ANTHROPIC_API_KEY"))
        # The x-amzn-request-context header carries the caller's address only when the
        # Lambda Web Adapter wrote it. Anywhere else a caller can send any value, so it is
        # trusted only on Lambda, or when ROOTCAUSE_TRUST_REQUEST_CONTEXT=1 says so.
        flag = env.get("ROOTCAUSE_TRUST_REQUEST_CONTEXT")
        self.trust_request_context = (
            flag.lower() in {"1", "true", "yes"}
            if flag is not None
            else bool(env.get("AWS_LAMBDA_FUNCTION_NAME"))
        )


def web_settings() -> WebSettings:
    load_secrets(("GH_TOKEN", "ANTHROPIC_API_KEY"))
    table = os.environ.get("ROOTCAUSE_QUOTA_TABLE")
    return WebSettings(os.environ, DynamoQuota(table) if table else MemoryQuota())


def load_demo_case(path: Path) -> Case:
    return load_case(path)


def web_fetch(repo: str, run_id: int, gh: GhCli | None = None) -> Case:
    """A failed run of a public repository. The privacy check keeps a too-broad token from
    showing a private repository's logs to a visitor."""
    gh = gh or GhCli()
    try:
        if gh.gh(["api", f"repos/{repo}", "--jq", ".private"]).strip() != "false":
            raise TriageRefused("Only public repositories can be read.")
        raw = gh.fetch(repo, run_id)
    except subprocess.CalledProcessError as e:
        raise TriageRefused("GitHub did not return that run. Check the address.") from e
    except (ValueError, OSError, subprocess.TimeoutExpired) as e:
        raise TriageRefused("That run could not be read.") from e
    if raw.run.get("conclusion") != "failure":
        raise TriageRefused("That run did not fail, so there is nothing to explain.")
    if not raw.failed_log.strip():
        raise TriageRefused("GitHub has no log for the failed jobs. Logs expire after a while.")
    return case_from_raw(raw)


class WebVerdict(BaseModel):
    repo: str
    what_failed: str
    truth_class: TruthClass | None
    commit: str | None
    summary: str
    lines: list[str]
    by: str
    cost_usd: float = 0.0
    note: str | None = None


async def web_verdict(
    case: Case,
    *,
    repo: str,
    settings: WebSettings,
    allow_model: bool,
    model: LLMProvider | None = None,
    recorded: dict[str, Any] | None = None,
) -> WebVerdict:
    """The free rules, then one small model when they abstain and the day's model quota
    allows. `model` replaces the Anthropic provider in tests. A recorded example passes
    `recorded`, a bundled committed run that answers in the model's place, as in the demo."""
    events = open_events()
    result = await RulesEngine().investigate(case, events=events)
    by, cost, note = "free rules", 0.0, None
    if held := fired_rule(result.note):
        note = f"Rule {held} fired but is set to abstain until it proves precise."
    if result.answer is None and recorded is not None:
        result = replay_recorded(case, recorded).result
        by = f"{recorded['config']}, a recorded run from the benchmark sweep (no model called)"
    elif result.answer is None and allow_model and (settings.has_model_key or model):
        today = f"model:{datetime.now(UTC):%Y%m%d}"
        if not settings.quota.take(today, settings.model_per_day):
            note = "The model reached its daily limit, so only the rules ran."
        else:
            try:
                llm = model or anthropic_provider.AnthropicProvider(settings.model, "medium")
                result = await _run(
                    case, llm, events, settings.model_budget_usd, Mode.SINGLE,
                    approve=False, brief=CITE_BRIEF,
                )  # fmt: skip
                by, cost = settings.model, result.cost_usd
            except anthropic.APIError:
                note = "The model could not be reached, so only the rules ran."
    answer = result.answer
    commits = {d.id for d in case.store.deploys}
    cited = set(answer.evidence if answer else [])
    shown = [line for line in case.store.logs if line.id in cited]
    shown = shown or failing_lines(case.store.logs, case.store.spans)
    # A failure the patterns do not recognise still shows the end of its log.
    shown = shown or case.store.logs[-8:]
    return WebVerdict(
        repo=repo,
        what_failed=case.scenario.alert.summary,
        truth_class=category_class(answer.category) if answer else None,
        commit=next((e for e in (answer.evidence if answer else []) if e in commits), None),
        summary=answer.summary if answer else "",
        lines=[line.message[:240] for line in shown[:8]],
        by=by,
        cost_usd=round(cost, 6),
        note=note,
    )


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


def read_results(
    source: str, *, strict_service: bool = False, pass_at: float | None = None
) -> list[RunRecord]:
    """A JSONL file with one run per line (case, passed, optional cost and error),
    another harness's results (adapters/eval_logs.py) with an optional :SCORE, or
    SWEEP_DIR:CONFIG for one configuration of a sweep results directory."""
    path = Path(source)
    if path.exists():
        return read_eval_log(path, pass_at=pass_at)
    folder, _, name = source.rpartition(":")
    if not folder or not Path(folder).exists():
        raise ValueError(f"{source}: not a results file or directory, and not SWEEP_DIR:CONFIG")
    if not (Path(folder) / SPEC).is_file():
        return read_eval_log(Path(folder), name, pass_at)
    if pass_at is not None:
        raise ValueError(f"{source}: a sweep is graded pass or fail, so --pass-at has no use")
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
        # Load inside the gate: every task starts at once, and a case's logs can be large,
        # so loading before the gate held all of them in memory together.
        async with gate:
            case = load_case(path)
            if (config.name, case.scenario.id, rep) in done:
                counts["skipped"] += 1
                return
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
    # The cheap config's runs the cheap rung could keep (answered, no escalating lint), as
    # (case, stated confidence, passed): what application/conformal.py calibrates on.
    cheap_points: list[tuple[str, float, bool]] = []


async def ladder_replay(
    sweep_dir: Path,
    cheap: str,
    strong: str,
    states: dict[str, State] = STATES,
    accept_at: float = 0.0,
) -> LadderReplay:
    """Replays a finished sweep as a ladder. Reads rows.jsonl and runs.sqlite read-only
    and writes nothing; the rules run in memory on the sweep's scenarios, each rule
    answering or abstaining as `states` says."""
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
        run = await investigate(case, RulesEngine(states), events=open_events(), budget_usd=0.0)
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
            confidence=answer.confidence if answer else None,
        )
    result = replay(
        cheap, strong, classes, rules, attempts[cheap], attempts[strong], spec.repeats, accept_at
    )
    kept = {(s.case, s.rep) for s in result.steps}
    cheap_points = [
        (key[0], a.confidence or 0.0, a.passed)
        for key, a in sorted(attempts[cheap].items())
        if key in kept and not escalation(a)
    ]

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
        replay=result, lints=table(False), lints_after_rules=table(True), rules=rule_table,
        cheap_points=cheap_points,
    )  # fmt: skip


class ConformalRun(BaseModel):
    calibrations: list[conformal.Calibration]
    readings: list[conformal.Reading] = []  # on the evaluated sweep, when one is given
    runs: int = 0  # ladder runs in the evaluated sweep
    ladder: Replay | None = None  # the evaluated sweep's ladder as calibrated
    as_set: Replay | None = None  # and as the code runs it today
    top: float | None = None  # highest cheap confidence in calibration (deviation D1)
    above_top: int = 0  # evaluated cheap answers above it
    every_unflagged: conformal.Reading | None = None  # descriptive, no guarantee


async def conformal_run(
    calibrate_on: Path,
    cheap: str,
    strong: str,
    alpha: float,
    delta: float,
    evaluate: Path | None = None,
) -> ConformalRun:
    """Calibrates the rules and the cheap model's confidence on one sweep (Learn then Test,
    docs/conformal-prereg.md) and, optionally, reads the frozen result on another. Reads the
    sweeps the way `ladder_replay` does; calls no model, writes nothing."""
    dev = await ladder_replay(calibrate_on, cheap, strong, ALL_ANSWER)
    cals = conformal.calibrate(dev.rules, dev.cheap_points, alpha, delta)
    if evaluate is None:
        return ConformalRun(calibrations=cals)
    test = await ladder_replay(evaluate, cheap, strong, ALL_ANSWER)
    by_case = {case: (rule, ok) for case, rule, ok in test.rules}
    per_run = [(s.case, *by_case[s.case]) for s in test.replay.steps]  # a rule repeats per run
    readings = [
        conformal.read(c, conformal.rule_points(per_run, c.name))
        if c.name != conformal.CHEAP
        else conformal.read(c, test.cheap_points)
        for c in cals
    ]
    # shortcut: the cheap threshold is calibrated on every case; if a rule is ever certified it
    # must be recalibrated on the cases that rule leaves (docs/conformal-prereg.md). Unreachable
    # today: nothing is certified.
    calibrated = await ladder_replay(
        evaluate, cheap, strong, conformal.states(cals), conformal.accept_at(cals)
    )
    as_set = await ladder_replay(evaluate, cheap, strong, STATES)
    top = max((s for _, s, _ in dev.cheap_points), default=None)
    everything = conformal.Calibration(
        name="every unflagged cheap answer", alpha=alpha, delta=delta, levels=[], threshold=0.0
    )
    return ConformalRun(
        calibrations=cals, readings=readings, runs=len(test.replay.steps),
        ladder=calibrated.replay, as_set=as_set.replay, top=top,
        above_top=sum(top is not None and s > top for _, s, _ in test.cheap_points),
        every_unflagged=conformal.read(everything, test.cheap_points),
    )  # fmt: skip


async def recorded_ladder_run(
    sweep_dir: Path, cheap: str, strong: str, case: Case, rep: int,
    states: dict[str, State] = STATES,
) -> tuple[str, dict[str, Any]] | None:  # fmt: skip
    """The committed run the ladder takes its answer from for one case and repeat, with the
    rules as `states` sets them: the cheap config's, or the strong config's when the cheap
    answer would escalate. None when the rules answer. The same choice as `ladder_replay`;
    reads the sweep, calls no model."""
    rules = await investigate(case, RulesEngine(states), events=open_events(), budget_usd=0.0)
    if rules.result.outcome is Outcome.ANSWERED:
        return None
    sid = case.scenario.id
    rows = [r for r in read_sweep(sweep_dir)[0] if r.config in (cheap, strong)]
    joined = join_runs(rows, read_outcomes(sweep_dir / "runs.sqlite"))
    runs = {(r.config, r.scenario_id, r.rep): joined[i] for i, r in enumerate(rows)}
    payload = runs[(cheap, sid, rep)]
    answer = Diagnosis.model_validate(payload["answer"]) if payload.get("answer") else None
    calls = [ToolCall.model_validate(c) for c in payload.get("tool_calls", [])]
    cheap_attempt = Attempt(
        passed=False, cost=0.0, answered=answer is not None,
        flags=flags(case.store, answer, calls, rules.result.answer),
    )  # fmt: skip
    if escalation(cheap_attempt):
        return strong, runs[(strong, sid, rep)]
    return cheap, payload


DEMO_SWEEP = "results/sweeps/ci-test-2026-11-23"
DEMO_LADDER = ("haiku-5.5-high-cite", "opus-5.5-high-cite")


class RecordedAnswer(BaseModel):
    """A committed model run, bundled for the no-key demo, and its grade now."""

    config: str
    rep: int
    result: RunResult[Diagnosis]
    grade: Grade


def replay_recorded(case: Case, recorded: dict[str, Any]) -> RecordedAnswer:
    """Grades a bundled copy of a committed run (`demo/recorded.json`) with today's grader.
    Nothing is called: the answer is the one the model gave when the sweep ran."""
    result = RunResult[Diagnosis].model_validate(recorded["run"])
    graded = grade(
        case, result, provider=recorded["config"], mode=Mode.SINGLE.value,
        tool_calls=len(result.tool_calls),
    )  # fmt: skip
    return RecordedAnswer(
        config=recorded["config"], rep=recorded["rep"], result=result, grade=graded
    )


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:12]


def _git_commit() -> str | None:
    """The commit this code came from: the Actions checkout's, else the source tree's."""
    if sha := os.environ.get("GITHUB_SHA"):
        return sha
    try:
        out = subprocess.run(
            ["git", "-C", str(Path(__file__).parent), "rev-parse", "HEAD"],
            capture_output=True, text=True, check=True, timeout=10,
        )  # fmt: skip
    except OSError, subprocess.SubprocessError:
        return None
    return out.stdout.strip() or None


def _version() -> str | None:
    try:
        return metadata.version("rootcause-agent")
    except metadata.PackageNotFoundError:
        return None


def build_stamp(provider: Engine) -> Stamp:
    """The stamp fields that hold for a whole pass; `models` is filled per verdict."""
    rules_src = b"".join(
        Path(m.__file__ or "").read_bytes() for m in (triage_rules, ladder_rules, rules_engine)
    )
    brief = getattr(provider, "brief", None)
    return Stamp(
        version=_version(),
        git_commit=_git_commit(),
        rules_hash=_sha(rules_src),
        brief_hash=_sha(brief.encode()) if isinstance(brief, str) else None,
    )


def _spent_today(ledger: Path, provider: str, now: datetime) -> float:
    """This provider's spend for the UTC day, live triage and canaries together."""
    verdicts, _ = ledger_io.read(ledger)
    live = sum(v.cost_usd for v in verdicts
               if v.provider == provider and v.triaged_at.date() == now.date())  # fmt: skip
    canaries = sum(c.cost_usd for c in ledger_io.read_canaries(ledger)
                   if c.provider == provider and c.ran_at.date() == now.date())  # fmt: skip
    return live + canaries


CANARIES = Path("docs/monitor-canaries.csv")
CANARY_CASES = Path("benchmarks/ci/dev")


def canary_list(path: Path = CANARIES) -> list[dict[str, str]]:
    import csv

    with path.open() as f:
        return list(csv.DictReader(f))


class CanaryPass(BaseModel):
    ran: int
    skipped: dict[str, int]


async def canary_pass(
    ledger: Path,
    provider: Engine,
    *,
    now: datetime,
    budget_usd: float = 0.5,
    daily_cap_usd: float | None = None,
    canaries: Path = CANARIES,
    cases: Path = CANARY_CASES,
    events: EventLog | None = None,
) -> CanaryPass:
    """Triage each canary once per UTC day and append a canary row. The rules cost
    nothing; a model rung counts toward `daily_cap_usd` with live triage, and the canaries
    run first in the workflow so the cap never leaves the check blind."""
    events = events or open_events()
    if any(c.provider == provider.name and c.ran_at.date() == now.date()
           for c in ledger_io.read_canaries(ledger)):  # fmt: skip
        return CanaryPass(ran=0, skipped={"already ran today": 1})
    spent = _spent_today(ledger, provider.name, now)
    ran, skipped = 0, {}
    for pick in canary_list(canaries):
        if daily_cap_usd is not None and spent >= daily_cap_usd:
            skipped["daily spend cap reached"] = skipped.get("daily spend cap reached", 0) + 1
            continue
        case = load_case(cases / pick["id"])
        budget = budget_usd if daily_cap_usd is None else min(budget_usd, daily_cap_usd - spent)
        step: LadderStep | None = None
        if isinstance(provider, LadderEngine):
            step = await ladder_triage(case, provider, events=events, budget_usd=budget)
            result = step.result
        else:
            result = await triage_ci(case, provider, events=events, budget_usd=budget)
        spent += result.cost_usd
        g = grade(case, result, provider=provider.name, mode=Mode.SINGLE.value,
                  tool_calls=len(result.tool_calls))  # fmt: skip
        rules_only = isinstance(provider, RulesEngine)
        outcome = (
            "abstained"
            if result.answer is None
            else "right"
            if g.class_ok and g.commit_ok
            else "wrong"
        )
        # A rule set to abstain (triage.STATES) still fires: its canary checks that the
        # named rule fired, so a regression in rule code still shows.
        if rules_only and (held := fired_rule(result.note)):
            outcome = "right" if held == pick["rule_path"] else "wrong"
        row = CanaryRow.model_validate(
            {
                "case_id": pick["id"],
                "provider": provider.name,
                "ran_at": now,
                # Only the rules may abstain on purpose; any model is expected to be right.
                "expected": pick["rules_expect"] if rules_only else "right",
                "result": outcome,
                "rung": step.rung if step else None,
                "deterministic": rules_only or (step is not None and step.rung == "rules"),
                "cost_usd": result.cost_usd,
            }
        )
        ledger_io.append(ledger, [row])
        ran += 1
    return CanaryPass(ran=ran, skipped=skipped)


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
    daily_cap_usd: float | None = None,
    exclude: frozenset[tuple[str, int]] = frozenset(),
    gh: GhCli | None = None,
    events: EventLog | None = None,
) -> MonitorPass:
    """One pass of the online monitor over a repository: triage sampled new breaks, label
    the sampled verdicts whose break has resolved, append both to the ledger. Read-only
    against GitHub; the only write is the ledger.

    `daily_cap_usd` caps what this provider spends on triage per UTC day, counted from
    the ledger, so several passes in one day share it. `exclude` holds (repo, run id)
    pairs never to triage: the benchmark's own cases, so live numbers stay out of
    sample."""
    gh = gh or GhCli()
    events = events or open_events()
    branch = mg.default_branch(gh, repo)
    found = mg.breaks(mg.list_runs(gh, repo, since), branch)
    verdicts, labels = ledger_io.read(ledger)
    triaged = {(v.repo, v.run_id) for v in verdicts if v.provider == provider.name}
    spent_today = _spent_today(ledger, provider.name, now)
    labelled = {(lab.repo, lab.run_id) for lab in labels}
    stamp = build_stamp(provider)
    skipped: dict[str, int] = {}
    n_sampled = n_triaged = n_labelled = n_read = 0

    def record(row: LiveVerdict | LiveLabel) -> None:
        # Written as made, so a later crash cannot lose spend the daily cap must see.
        ledger_io.append(ledger, [row])

    # Newest first: old logs expire. An unreadable break writes no row, so reads are
    # bounded too, or every pass would spend its request budget on the same dead runs.
    for b in reversed(found):
        if not sampled(repo, b.run_id, sample):
            continue
        n_sampled += 1
        k = (repo, b.run_id)
        if k in exclude:
            skipped["a benchmark case"] = skipped.get("a benchmark case", 0) + 1
            continue
        capped = daily_cap_usd is not None and spent_today >= daily_cap_usd
        if capped and k not in triaged:
            skipped["daily spend cap reached"] = skipped.get("daily spend cap reached", 0) + 1
        need_triage = (
            k not in triaged and n_triaged < max_new and n_read < 3 * max_new and not capped
        )
        need_label = k not in labelled and b.fixed is not None and (need_triage or k in triaged)
        if not (need_triage or need_label):
            continue
        n_read += need_triage
        try:
            raw = mg.fetch(gh, repo, b, branch)
        except subprocess.CalledProcessError:
            # A rate limit or an outage: nothing is recorded, so the next pass retries.
            skipped["a gh call failed"] = skipped.get("a gh call failed", 0) + 1
            continue
        if isinstance(raw, str):
            skipped[raw] = skipped.get(raw, 0) + 1
            if k in triaged and need_label:
                record(
                    LiveLabel(
                        repo=repo, run_id=b.run_id, labelled_at=now, truth_class=None, reason=raw
                    )
                )
                n_labelled += 1
            continue
        if need_triage:
            try:
                case = case_from_raw(raw)
            except ValueError as e:
                # A run that failed before any job started has nothing to triage.
                skipped[str(e)] = skipped.get(str(e), 0) + 1
                continue
            budget = budget_usd
            if daily_cap_usd is not None:
                budget = max(0.0, min(budget_usd, daily_cap_usd - spent_today))
            step: LadderStep | None = None
            if isinstance(provider, LadderEngine):
                step = await ladder_triage(case, provider, events=events, budget_usd=budget)
                result = step.result
            else:
                result = await triage_ci(case, provider, events=events, budget_usd=budget)
            spent_today += result.cost_usd
            answer = result.answer
            # What the first rule that fires says, answering or not: the disagreement lint
            # reads it on a model's answer, and the ledger keeps it for the rule lifecycle.
            said = (await RulesEngine(ALL_ANSWER).investigate(case, events=events)).answer
            rule = said if answer is not None and not isinstance(provider, RulesEngine) else None
            commits = case.store.list_deploys()
            deploy_ids = {d.id for d in case.store.deploys}
            record(
                LiveVerdict(
                    repo=repo,
                    run_id=b.run_id,
                    provider=provider.name,
                    run_url=b.red.get("html_url", ""),
                    failed_at=datetime.fromisoformat(b.red["created_at"]),
                    triaged_at=now,
                    outcome=result.outcome.value,
                    truth_class=category_class(answer.category) if answer else None,
                    commit=next(
                        (
                            e
                            for e in (answer.evidence if answer else [])
                            if e in {d.id for d in case.store.deploys}
                        ),
                        None,
                    ),
                    rule=triage_rule(answer.summary) if answer else fired_rule(result.note),
                    flags=flags(case.store, answer, result.tool_calls, rule),
                    cost_usd=result.cost_usd,
                    rung=step.rung if step else None,
                    triggers=step.triggers if step else [],
                    rung_costs=step.rung_costs if step else {},
                    n_commits=len(commits),
                    head_commit=commits[-1].id if commits else None,
                    schema_version=LEDGER_SCHEMA,
                    finding=RuleFinding(
                        rule=triage_rule(said.summary) or "",
                        truth_class=category_class(said.category),
                        commit=next((e for e in said.evidence if e in deploy_ids), None),
                    )
                    if said
                    else None,
                    stamp=stamp.model_copy(
                        update={
                            "models": step.rung_models
                            if step
                            else {"model": result.models}
                            if result.models
                            else {}
                        }
                    ),
                )
            )
            n_triaged += 1
        if need_label:
            try:
                resolved = mg.resolve(gh, repo, b, raw)
            except subprocess.CalledProcessError:
                skipped["a gh call failed"] = skipped.get("a gh call failed", 0) + 1
                continue
            if resolved is not None:
                record(
                    LiveLabel(
                        repo=repo,
                        run_id=b.run_id,
                        labelled_at=now,
                        truth_class=resolved.truth_class,
                        commit=resolved.commit,
                        reason=resolved.reason,
                    )
                )
                n_labelled += 1
    return MonitorPass(
        breaks=len(found),
        sampled=n_sampled,
        triaged=n_triaged,
        labelled=n_labelled,
        skipped=skipped,
    )


BENCHMARK_LABELS = Path("benchmarks/ci/labels.csv")


def benchmark_runs(labels: Path = BENCHMARK_LABELS) -> frozenset[tuple[str, int]]:
    """(repo, run id) of every benchmark case, dev and test, so the monitor never
    triages one and live numbers stay out of sample."""
    import csv

    if not labels.exists():
        return frozenset()
    with labels.open() as f:
        return frozenset(
            (row["repo"], int(row["run_url"].rstrip("/").rsplit("/", 1)[-1]))
            for row in csv.DictReader(f)
        )


def live_summaries(ledger: Path, *, now: datetime, provider: str | None = None) -> list[Any]:
    """The all-time live numbers of each provider in the ledger (application/live.py)."""
    from rootcause.application.live import summarize

    verdicts, labels = ledger_io.read(ledger)
    rows = join(verdicts, labels)
    names = sorted({v.provider for v in verdicts}) if provider is None else [provider]
    return [summarize(rows, provider=name, now=now) for name in names]


def live_canaries(ledger: Path) -> list[CanaryRow]:
    return ledger_io.read_canaries(ledger)


def live_rows(ledger: Path) -> list[Scored]:
    """The joined ledger rows, latest verdict and label per run (application/monitor.join)."""
    verdicts, labels = ledger_io.read(ledger)
    return join(verdicts, labels)


def monitor_report(
    ledger: Path, *, provider: str, now: datetime, **thresholds: Any
) -> MonitorReport:
    verdicts, labels = ledger_io.read(ledger)
    report = evaluate_monitor(join(verdicts, labels, provider), provider=provider, now=now,
                              **thresholds)  # fmt: skip
    report.checks.append(canary_check(ledger_io.read_canaries(ledger), provider=provider, now=now))
    return report


LIVE_SETS = Path("benchmarks/live")
FROZEN_LIST = "frozen.sha256"  # one line per set: "<sha256 of its manifest.json>  YYYY-MM"
# benchmarks/ci/labels.csv's columns, plus which labelling rule gave the label.
LIVE_LABEL_COLUMNS = (
    "id",
    "repo",
    "licence",
    "round",
    "label_source",
    "category",
    "guilty_commit",
    "class",
    "split",
    "commits_under_test",
    "head_commit",
    "run_url",
    "label_rule",
)
SINCE_BEFORE_BREAK = timedelta(days=30)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def frozen_runs(root: Path = LIVE_SETS) -> frozenset[tuple[str, int]]:
    """(repo, run id) of every case in a committed live set, dev and test."""
    return frozenset(
        (c.repo, c.run_id)
        for m in sorted(root.glob("*/manifest.json"))
        for c in Manifest.model_validate_json(m.read_text()).cases
    )


def verify_frozen(root: Path = LIVE_SETS) -> list[str]:
    """What changed in the committed live sets: a file added, removed or edited since its
    set was frozen, or a manifest that no longer matches the frozen list. Empty when none."""
    problems: list[str] = []
    listed = {}
    if (root / FROZEN_LIST).exists():
        for line in (root / FROZEN_LIST).read_text().splitlines():
            digest, month = line.split()
            listed[month] = digest
    sets = {p.name for p in root.iterdir() if p.is_dir()} if root.exists() else set()
    for month in sorted(sets | set(listed)):
        manifest = root / month / "manifest.json"
        if month not in listed or not manifest.exists():
            problems.append(f"{month}: in {FROZEN_LIST} or on disk, not both")
            continue
        if _sha256(manifest) != listed[month]:
            problems.append(f"{month}: manifest.json changed")
        files = Manifest.model_validate_json(manifest.read_text()).files
        on_disk = {
            p.relative_to(root / month).as_posix(): p
            for p in (root / month).rglob("*")
            if p.is_file() and p.name != "manifest.json"
        }
        for rel in sorted(set(files) | set(on_disk)):
            if rel not in on_disk or rel not in files:
                problems.append(f"{month}/{rel}: added or removed")
            elif _sha256(on_disk[rel]) != files[rel]:
                problems.append(f"{month}/{rel}: changed")
    return problems


def _frozen_case(raw: RawRun, c: FrozenCase) -> Case | str:
    """The run as a benchmark case with the ledger's label as its truth, or why not."""
    try:
        case = case_from_raw(raw)
    except ValueError as e:
        return str(e)
    service = c.repo.rsplit("/", 1)[-1]
    if c.truth_class == "change":
        guilty = next(
            (d.id for d in case.store.deploys if c.commit and c.commit.startswith(d.id)), None
        )
        if guilty is None:
            return "the labelled commit is not among the commits under test"
        config = "config" in c.reason or "workflow" in c.reason
        category, evidence = (
            (Category.CONFIG_CHANGE if config else Category.BAD_CODE_DEPLOY),
            [guilty],
        )
    else:
        # As the miner does for its own commit-free labels: the first five error lines.
        category = Category.INFRASTRUCTURE
        evidence = [log.id for log in case.store.logs if log.level == "error"][:5]
        if not evidence:
            return "no error log line to cite for a commit-free cause"
    truth = GroundTruth(
        category=category, service=service, required_evidence_any=evidence, grading="class"
    )
    case.scenario = case.scenario.model_copy(update={"id": c.id, "truth": truth})
    return case


def freeze_month(
    ledger: Path,
    month: str,
    *,
    cutoff: datetime,
    out: Path = LIVE_SETS,
    gh: GhCli | None = None,
    exclude: frozenset[tuple[str, int]] | None = None,
) -> Manifest | None:
    """Freezes the labelled breaks that failed in `month` into `out/month/`, split by
    repository into dev and test (application/freeze.py). Each run is read back through
    read-only `gh` calls, the way the monitor read it. Writes nothing and returns None when
    no break qualifies; refuses a month that is already frozen."""
    import csv
    import gzip

    target = out / month
    if target.exists():
        raise ValueError(f"{target} exists: a frozen set never changes")
    verdicts, labels = ledger_io.read(ledger)
    skip = (benchmark_runs() | frozen_runs(out)) if exclude is None else exclude
    picks = pick_frozen(verdicts, labels, month=month, cutoff=cutoff, exclude=skip)
    if not picks:
        return None
    gh = gh or GhCli()
    kept: list[FrozenCase] = []
    unreadable: list[Unreadable] = []
    cases: dict[str, tuple[Case, RawRun]] = {}
    for repo in sorted({c.repo for c in picks}):
        mine = [c for c in picks if c.repo == repo]
        branch = mg.default_branch(gh, repo)
        since = (min(c.failed_at for c in mine) - SINCE_BEFORE_BREAK).date().isoformat()
        found = {b.run_id: b for b in mg.breaks(mg.list_runs(gh, repo, since), branch)}
        for c in mine:
            b = found.get(c.run_id)
            raw = mg.fetch(gh, repo, b, branch) if b else "the break is no longer listed"
            built = _frozen_case(raw, c) if isinstance(raw, RawRun) else raw
            if isinstance(built, str):
                unreadable.append(Unreadable(id=c.id, reason=built))
                continue
            assert isinstance(raw, RawRun)
            kept.append(c)
            cases[c.id] = (built, raw)
    if not kept:
        return None
    rows: list[dict[str, object]] = []
    for c in sorted(kept, key=lambda c: c.id):
        case, raw = cases[c.id]
        write_case(
            case, target / c.side / c.id, note=f"Frozen from {c.run_url}. Label: {c.reason}."
        )
        logs = target / c.side / c.id / "logs.jsonl"
        (logs.parent / "logs.jsonl.gz").write_bytes(gzip.compress(logs.read_bytes(), mtime=0))
        logs.unlink()
        prov = target / "provenance" / c.id
        prov.mkdir(parents=True)
        run_json = json.dumps(raw.run, indent=2, sort_keys=True).encode()
        (prov / "run.json.gz").write_bytes(gzip.compress(run_json, mtime=0))
        (prov / "commits.json").write_text(json.dumps(raw.commits, indent=2) + "\n")
        (prov / "case.json").write_text(c.model_dump_json(indent=2) + "\n")
        deploys = case.store.deploys
        rows.append({
            "id": c.id, "repo": c.repo, "licence": "", "round": month,
            "label_source": "rerun" if c.label_source == "rerun" else "rule",
            "category": case.scenario.truth.category.value if case.scenario.truth else "",
            "guilty_commit": c.commit[:10] if c.commit else "", "class": c.truth_class,
            "split": c.side, "commits_under_test": len(deploys),
            "head_commit": deploys[-1].id if deploys else "", "run_url": c.run_url,
            "label_rule": c.label_source,
        })  # fmt: skip
    with (target / "labels.csv").open("w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(LIVE_LABEL_COLUMNS)
        writer.writerows([r[col] for col in LIVE_LABEL_COLUMNS] for r in rows)
    manifest = Manifest(
        month=month, cutoff=cutoff, seed=SPLIT_SEED, dev_share=DEV_SHARE,
        ledger_sha256=_sha256(ledger), cases=kept, unreadable=unreadable,
        files={
            p.relative_to(target).as_posix(): _sha256(p)
            for p in sorted(target.rglob("*")) if p.is_file()
        },
    )  # fmt: skip
    (target / "manifest.json").write_text(manifest.model_dump_json(indent=2) + "\n")
    with (out / FROZEN_LIST).open("a") as f:
        f.write(f"{_sha256(target / 'manifest.json')}  {month}\n")
    return manifest


TRIAGE_SOURCE = Path("src/rootcause/application/triage.py")


def newest_set(root: Path = LIVE_SETS) -> tuple[str, Manifest] | None:
    found = sorted(root.glob("*/manifest.json"))
    if not found:
        return None
    return found[-1].parent.name, Manifest.model_validate_json(found[-1].read_text())


def loop_propose(ledger: Path, sets: Path = LIVE_SETS) -> Proposal:
    """The rule lifecycle on the ledger, evidence cut at the start of the newest set's month,
    so the set the gate reads informed nothing (application/loop.py)."""
    verdicts, labels = ledger_io.read(ledger)
    newest = newest_set(sets)
    cutoff = datetime.fromisoformat(f"{newest[0]}-01T00:00:00+00:00") if newest else None
    return RuleLifecycle(STATES, cutoff=cutoff).propose(verdicts, labels)


def apply_proposal(proposal: Proposal, source: Path = TRIAGE_SOURCE) -> None:
    source.write_text(flip_states(source.read_text(), proposal.changes))


def read_gate_log(path: Path) -> list[GateReading]:
    if not path.exists():
        return []
    lines = path.read_text().splitlines()
    return [GateReading.model_validate_json(x) for x in lines if x.strip()]


def loop_gate(
    ledger: Path, proposal: Proposal, log_path: Path, *, now: datetime, sets: Path = LIVE_SETS
) -> GateReading | None:
    """Judges `proposal` on the newest set's test part and appends the reading to the log,
    whatever it says. None when no set is frozen yet: nothing was read."""
    newest = newest_set(sets)
    if newest is None:
        return None
    month, manifest = newest
    verdicts, _ = ledger_io.read(ledger)
    reading = gate(
        manifest.cases, verdicts, set_month=month, baseline=STATES, proposal=proposal,
        log=read_gate_log(log_path), now=now,
    )  # fmt: skip
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("a") as f:
        f.write(reading.model_dump_json() + "\n")
    return reading


# --- The brief loop (application/brief_loop.py, docs/brief-loop.md) ----------------------------

CURRENT, EDITED = "current", "edited"
ROUNDS, FINAL = "rounds.jsonl", "final"
LOOKS = "final-looks.jsonl"  # beside the loops' directories: which final cases were read


class LoopIncompleteError(RuntimeError):
    """Some runs still end in harness errors. Nothing was judged; the same command resumes."""


class FinalLook(BaseModel):
    """Final cases a loop has read. Written before the read, so a crash cannot hide one."""

    loop: str
    mode: str
    at: datetime
    cases: list[str]


class SweepAnswers(BaseModel):
    """One configuration of a sweep directory: graded runs joined to what the agent said."""

    side: BriefSide
    runs: list[Failure]  # every scored run; `check` is empty for a pass

    @property
    def failures(self) -> list[Failure]:
        return [r for r in self.runs if r.check]


def sweep_answers(sweep_dir: Path, name: str) -> SweepAnswers:
    """Reads a finished sweep; runs nothing. Raises ValueError for an unknown configuration."""
    records = read_results(f"{sweep_dir}:{name}")
    spec = SweepSpec.model_validate_json((sweep_dir / SPEC).read_text())
    config = next(c for c in spec.configs if c.name == name)
    rows = [r for r in read_sweep(sweep_dir)[0] if r.config == name and not is_error(config, r)]
    logged = join_runs(rows, read_outcomes(sweep_dir / "runs.sqlite"))
    root = Path(spec.scenarios)
    alerts = {s.id: s.alert.render() for s in list_scenarios(root)}
    deploys = {sid: deploy_ids(root / sid) for sid in alerts}
    runs, cited, hedged = [], [], []
    for i, row in enumerate(rows):
        sid, said = row.scenario_id, logged[i].get("answer")
        answer = Diagnosis.model_validate(said) if said else None
        if answer:
            ids = set(answer.evidence)
            cited.append(len(ids))
            hedged.append(len(ids & deploys[sid]) > 1)
        steps = [step(c["name"], c["args"]) for c in logged[i]["tool_calls"]]
        check = failed_check(row.grade)
        runs.append(Failure(case=sid, alert=alerts[sid], check=check, answer=answer, steps=steps))
    n = len(cited) or 1
    side = BriefSide(runs=records, cited=sum(cited) / n, hedged=sum(hedged) / n)
    return SweepAnswers(side=side, runs=runs)


def model_proposer(provider: LLMProvider) -> Propose:
    async def propose(
        brief: str, failures: Sequence[Failure], rounds: Sequence[Round]
    ) -> tuple[BriefEdit | None, float]:
        prompt = proposal_prompt(brief, failures, rounds)
        try:
            edit, model, usage = await ask_for_edit(provider, prompt)
        except (ValueError, CompletionError) as e:
            raise LoopIncompleteError(f"no proposal: {e}. The same command resumes.") from e
        return edit, Budget(limit_usd=0, prices=PRICES).record(model, usage)

    return propose


def _loop_lock(spec: BriefLoopSpec) -> str:
    """One hash over what a loop is judged by: the spec, the starting brief, every file of
    every case, and the grader. A resumed loop with another hash is another experiment."""
    files = [Path(str(spec.config.brief)), Path(evals.__file__), Path(brief_loop_rules.__file__)]
    for root in (spec.tune, spec.final):
        files += sorted(p for p in Path(root).rglob("*") if p.is_file())
    parts = [spec.model_dump_json(), *(f"{p.parent.name}/{p.name} {_sha256(p)}" for p in files)]
    return _sha("\n".join(parts).encode())


def _looks(path: Path) -> list[FinalLook]:
    if not path.exists():
        return []
    return [FinalLook.model_validate_json(x) for x in path.read_text().splitlines() if x.strip()]


def check_brief_loop(spec: BriefLoopSpec, out: Path) -> tuple[list[Scenario], list[str]]:
    """The tuning cases and the final case ids. Raises ValueError, before anything is spent,
    when the two overlap, when a loop of this mode other than the one in `out` already read a
    final case, or when `out` holds a loop with another spec, brief, case or grader."""
    tuning = list_scenarios(Path(spec.tune))
    final = [s.id for s in list_scenarios(Path(spec.final))]
    if len(tuning) < 2 or len(final) < 2:
        raise ValueError(f"need at least 2 cases in {spec.tune} and in {spec.final}")
    if both := {s.id for s in tuning} & set(final):
        raise ValueError(f"in the tuning and the final cases: {', '.join(sorted(both))}")
    for look in _looks(out.parent / LOOKS):
        resumed = look.loop == spec.name and (out / FINAL).exists()
        if not resumed and look.mode == spec.mode and set(look.cases) & set(final):
            raise ValueError(
                f"{spec.final} was already read by loop {look.loop} on {look.at:%Y-%m-%d}: a "
                "second look at the same cases is not held out. Use cases no loop has read."
            )
    lock = out / "lock.txt"
    if lock.exists() and lock.read_text().strip() != _loop_lock(spec):
        raise ValueError(f"{out} holds a loop with another spec, brief, case set or grader")
    return tuning, final


def _open_loop(spec: BriefLoopSpec, out: Path) -> tuple[str, list[Round]]:
    """Locks the loop's directory. Returns the starting brief and the rounds already done."""
    out.mkdir(parents=True, exist_ok=True)
    (out / "lock.txt").write_text(_loop_lock(spec) + "\n")
    log = out / ROUNDS
    logged = log.read_text().splitlines() if log.exists() else []
    return Path(str(spec.config.brief)).read_text(), [Round.model_validate_json(x) for x in logged]


def _loop_sweep(
    spec: BriefLoopSpec, folder: Path, briefs: dict[str, str], scenarios: str, repeats: int
) -> SweepSpec:
    """Writes the briefs into the folder and returns the sweep that runs each on each case."""
    folder.mkdir(parents=True, exist_ok=True)
    configs = []
    for name, text in briefs.items():
        path = folder / f"{name}.md"
        path.write_text(text)
        configs.append(spec.config.model_copy(update={"name": name, "brief": str(path)}))
    name = f"{spec.name}-{folder.name}"
    return SweepSpec(name=name, repeats=repeats, scenarios=scenarios, configs=configs)


async def brief_loop(
    spec: BriefLoopSpec,
    out: Path,
    *,
    propose: Propose | None = None,
    make_engine: EngineFactory = sweep_engine,
    concurrency: int = 1,
    say: Callable[[str], None] = lambda _: None,
) -> LoopResult:
    """Runs or resumes a loop. Everything it writes is under `out`, plus one line in the looks
    file beside it; the starting brief is only read. The log holds one line per round, and a
    round's proposal is on disk before its runs start, so a stopped loop picks up where it was."""
    tuning, final = check_brief_loop(spec, out)
    start, rounds = _open_loop(spec, out)
    brief = replay_edits(start, rounds)
    if propose is None:
        proposer = ClaudeCodeCompletion(model=spec.proposer_model)
        propose = propose_prune if spec.mode == "prune" else model_proposer(proposer)

    async def run(folder: Path, briefs: dict[str, str], scenarios: str, repeats: int) -> float:
        """Each brief on each case, interleaved. Returns the spend on the scored runs; what a
        run that ended in a harness error spent is not in it."""
        sweep = _loop_sweep(spec, folder, briefs, scenarios, repeats)
        errors: list[Row] = []
        for _ in range(3):  # a round with missing runs is not judged, so retry them first
            await run_sweep(sweep, folder, make_engine=make_engine, concurrency=concurrency)
            rows, errors = read_sweep(folder)
            if not errors:
                write_sweep_report(folder)
                return sum(r.grade.cost_usd for r in rows)
        raise LoopIncompleteError(
            f"{len(errors)} runs in {folder} still end in harness errors, the first with: "
            f"{errors[0].grade.note}. Run the same command again to resume."
        )

    first = await run(out / "round-00", {CURRENT: start}, spec.tune, spec.repeats)
    spent = first + sum(r.cost_usd for r in rounds)
    round_cost = 2 * first
    final_cost = 2 * first * len(final) * spec.final_repeats / (len(tuning) * spec.repeats)
    while True:
        judged = next((r for r in reversed(rounds) if r.report), None)
        latest = sweep_answers(
            out / f"round-{judged.n if judged else 0:02}",
            EDITED if judged and judged.kept else CURRENT,
        )
        rate = 1 - len(latest.failures) / len(latest.runs)
        if spec.mode == "improve" and rate >= spec.target:
            stopped = f"the tuning pass rate reached {spec.target:.0%}"
            break
        if len(rounds) >= spec.max_rounds:
            stopped = f"{spec.max_rounds} rounds done"
            break
        if spent + round_cost + final_cost > spec.max_usd:
            stopped = f"another round and the final read would pass ${spec.max_usd:.2f}"
            break
        n = len(rounds) + 1
        folder = out / f"round-{n:02}"
        saved = folder / "edit.json"
        asked = 0.0
        if saved.exists():
            edit = BriefEdit.model_validate_json(saved.read_text())
        else:
            proposal, asked = await propose(brief, latest.failures, rounds)
            if proposal is None:
                stopped = "nothing left to try"
                break
            edit = proposal
            folder.mkdir(parents=True, exist_ok=True)
            saved.write_text(edit.model_dump_json(indent=2) + "\n")
        done = Round(n=n, edit=edit, kept=False, reason="", cost_usd=asked)
        try:
            edited = apply_edit(brief, edit)
            if names := leaked(edit, brief, tuning):
                raise ValueError(f"names a tuning case's own {', '.join(names)}")
        except ValueError as e:
            done.reason = f"refused: {e}"
        else:
            done.cost_usd += await run(
                folder, {CURRENT: brief, EDITED: edited}, spec.tune, spec.repeats
            )
            sides = [sweep_answers(folder, name).side for name in (CURRENT, EDITED)]
            done.kept, done.reason, done.report = decide(edit.op, *sides)
            brief = edited if done.kept else brief
        spent += done.cost_usd
        rounds.append(done)
        _append(out / ROUNDS, done.model_dump_json())
        say(done.line())

    result = LoopResult(
        name=spec.name, mode=spec.mode, stopped=stopped, rounds=rounds, tuning_rate=rate,
        spent_usd=spent, brief=brief, verdict="unchanged",
    )  # fmt: skip
    if brief != start:
        folder = out / FINAL
        if not folder.exists():
            folder.mkdir()
            look = FinalLook(loop=spec.name, mode=spec.mode, at=datetime.now(UTC), cases=final)
            _append(out.parent / LOOKS, look.model_dump_json())
        say(f"reading the {len(final)} final cases, once")
        result.spent_usd += await run(
            folder, {CURRENT: start, EDITED: brief}, spec.final, spec.final_repeats
        )
        before, after = (sweep_answers(folder, name) for name in (CURRENT, EDITED))
        result.verdict, result.why, result.final = final_verdict(before.side, after.side)
        result.pairs = blind_pairs(before.runs, after.runs, spec.name)
        (out / "pairs.md").write_text(pairs_markdown(result.pairs))
        key = {p.case: p.edited for p in result.pairs}
        (out / "pairs-key.json").write_text(json.dumps(key, indent=2) + "\n")
    (out / "brief.md").write_text(brief)
    (out / "report.md").write_text(result.markdown())
    return result
