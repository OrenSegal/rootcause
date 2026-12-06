"""The CI benchmark as an Inspect task (https://inspect.aisi.org.uk). Needs the inspect
extra: `uv sync --extra inspect`.

    uv run inspect eval src/rootcause/interfaces/inspect_ci.py@ci_benchmark \\
        -T baseline=head-commit --model mockllm/model

- Dataset: one sample per case of `benchmarks/ci/<split>`. The input is the alert
  text. The target is the truth's class, for display only.
- Scorer: `application.evals.grade`, the grader every published number came from. The
  scorer builds a `RunResult` from the Inspect transcript and hands it to `grade`; it
  has no pass rule of its own. Metrics: accuracy on each class, their mean (balanced
  accuracy) and raw accuracy.
- Solvers: `investigate()` gives a model the six read-only telemetry tools and
  `submit_diagnosis`, under the cite brief the held-out sweep used. `head_commit()` and
  `commit_count()` are the two free baselines of scripts/ci_baselines.py. They call no
  model: each reads the commits under test through `list_deploys` and submits a
  diagnosis. tests/test_inspect_ci.py checks that both reproduce the published
  held-out figures through this scorer.

No model has been run through this task. A model's numbers here would come from a
different loop than the published sweep (Inspect's generate loop, no rollback tool, no
budget), so they would not be comparable with docs/ci-benchmark.md without saying so.
"""

import json
from datetime import datetime
from functools import cache
from pathlib import Path
from typing import Any, Literal

from inspect_ai import Task, task
from inspect_ai.dataset import Sample
from inspect_ai.model import ChatMessageAssistant, ChatMessageSystem, ChatMessageTool
from inspect_ai.scorer import (
    Metric,
    SampleScore,
    Score,
    Scorer,
    Target,
    accuracy,
    metric,
    scorer,
)
from inspect_ai.solver import Generate, Solver, TaskState, solver
from inspect_ai.tool import Tool, ToolCall, tool
from inspect_ai.util import store
from pydantic import TypeAdapter, ValidationError

from rootcause import composition
from rootcause.application.agent import RunResult
from rootcause.application.ci_brief import CITE_BRIEF
from rootcause.application.evals import grade
from rootcause.application.executor import ToolCall as RecordedCall
from rootcause.application.investigator import SUBMIT_DIAGNOSIS
from rootcause.domain.answers import Diagnosis, Outcome
from rootcause.domain.scenario import Case, Category, TruthClass, category_class
from rootcause.domain.store import TelemetryStore

Baseline = Literal["head-commit", "commit-count"]
DIAGNOSIS = "diagnosis"  # the store key a submitted diagnosis is kept under
PROVIDER = "inspect"
_json = TypeAdapter(Any)


@cache
def _case(path: str) -> Case:
    return composition.load_case(Path(path))


def _dump(value: Any) -> str:
    return _json.dump_json(value).decode()


def resolve_root(root: str) -> Path:
    """`root` as given when it exists; otherwise the same relative path inside the
    checkout this file belongs to. `inspect eval FILE@task` runs from the file's own
    directory, where the default `benchmarks/ci` is not found."""
    path = Path(root)
    if path.is_dir() or path.is_absolute():
        return path
    in_checkout = Path(__file__).resolve().parents[3] / path
    return in_checkout if in_checkout.is_dir() else path


def samples(root: Path, split: str) -> list[Sample]:
    """One sample per case directory, in id order. Only the scenario file is read here;
    the telemetry is loaded when a sample runs."""
    paths = composition.discover(root / split)
    if not paths:
        raise FileNotFoundError(
            f"no cases under {root / split}: run from a checkout of the repository, "
            "or pass -T root=PATH to benchmarks/ci"
        )
    out = []
    for path in paths:
        scenario = composition.load_scenario(path)
        if scenario.truth is None or scenario.truth.grading != "class":
            raise ValueError(f"{scenario.id} is not a class-graded case")
        out.append(
            Sample(
                id=scenario.id,
                input=scenario.alert.render(),
                target=category_class(scenario.truth.category),
                metadata={
                    "case_dir": str(path),
                    "truth_class": category_class(scenario.truth.category),
                    "split": split,
                },
            )
        )
    return out


# --- tools: the read-only telemetry tools of adapters/mcp_telemetry.py, on one case ---


def _when(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


@tool
def query_logs(telemetry: TelemetryStore) -> Tool:
    async def execute(
        service: str | None = None,
        level: str | None = None,
        contains: str | None = None,
        since: str | None = None,
        until: str | None = None,
        limit: int = 50,
    ) -> str:
        """Search log lines, oldest first. Each line has an id you can cite.

        Args:
            service: Only lines of this service (in a CI run, the job).
            level: Only lines at this level: debug, info, warn or error.
            contains: Only lines containing this text, ignoring case.
            since: Only lines at or after this ISO-8601 time.
            until: Only lines at or before this ISO-8601 time.
            limit: The most lines to return, at most 200.
        """
        lines = telemetry.query_logs(
            service, level, contains, _when(since), _when(until), min(limit, 200)
        )
        return _dump(lines)

    return execute


@tool
def query_metrics(telemetry: TelemetryStore) -> Tool:
    async def execute(service: str, name: str | None = None) -> str:
        """Return metric time series for a service.

        Args:
            service: The service.
            name: One series by name. All series when omitted.
        """
        return _dump(telemetry.query_metrics(service, name))

    return execute


@tool
def search_traces(telemetry: TelemetryStore) -> Tool:
    async def execute(
        service: str, min_duration_ms: float = 0, status: str | None = None, limit: int = 10
    ) -> str:
        """Find root spans for a service, slowest first. Use get_trace for the full tree.

        Args:
            service: The service.
            min_duration_ms: Only spans at least this long.
            status: Only spans with this status: ok or error.
            limit: The most spans to return, at most 50.
        """
        return _dump(telemetry.search_traces(service, min_duration_ms, status, min(limit, 50)))

    return execute


@tool
def get_trace(telemetry: TelemetryStore) -> Tool:
    async def execute(trace_id: str) -> str:
        """Return every span in a trace, ordered by start time.

        Args:
            trace_id: The trace id.
        """
        return _dump(telemetry.get_trace(trace_id))

    return execute


@tool
def list_deploys(telemetry: TelemetryStore) -> Tool:
    async def execute(
        service: str | None = None, since: str | None = None, until: str | None = None
    ) -> str:
        """List deploys, oldest first. In a CI run these are the commits under test.

        Args:
            service: Only deploys of this service.
            since: Only deploys at or after this ISO-8601 time.
            until: Only deploys at or before this ISO-8601 time.
        """
        return _dump(telemetry.list_deploys(service, _when(since), _when(until)))

    return execute


@tool
def diff_config(telemetry: TelemetryStore) -> Tool:
    async def execute(deploy_id: str) -> str:
        """Return the configuration keys a deploy changed, with before and after values.

        Args:
            deploy_id: The deploy id.
        """
        return _dump(telemetry.diff_config(deploy_id))

    return execute


@tool(name=SUBMIT_DIAGNOSIS.name)
def submit_diagnosis() -> Tool:
    async def execute(
        category: str,
        service: str,
        summary: str,
        evidence: list[str],
        recommended_action: str,
        confidence: float,
    ) -> str:
        """Report the root cause. Ends the investigation.

        Args:
            category: One of config_change, bad_code_deploy, resource_exhaustion,
                dependency_failure, infrastructure, no_incident.
            service: The service where the cause lives.
            summary: Two or three sentences.
            evidence: Ids returned by the tools that support this diagnosis.
            recommended_action: What to do next.
            confidence: 0 to 1.
        """
        store().set(
            DIAGNOSIS,
            {
                "category": category,
                "service": service,
                "summary": summary,
                "evidence": evidence,
                "recommended_action": recommended_action,
                "confidence": confidence,
            },
        )
        return "Diagnosis recorded."

    return execute


def telemetry_tools(telemetry: TelemetryStore) -> list[Tool]:
    return [
        query_logs(telemetry),
        query_metrics(telemetry),
        search_traces(telemetry),
        get_trace(telemetry),
        list_deploys(telemetry),
        diff_config(telemetry),
    ]


# --- solvers ---


@solver
def investigate(max_steps: int = 15) -> Solver:
    """A model with the read-only telemetry tools, under the cite brief. Stops when a
    diagnosis is submitted, the model stops calling tools, or after `max_steps` turns."""

    async def solve(state: TaskState, generate: Generate) -> TaskState:
        case = _case(state.metadata["case_dir"])
        state.tools = [*telemetry_tools(case.store), submit_diagnosis()]
        state.messages.insert(0, ChatMessageSystem(content=CITE_BRIEF))
        for _ in range(max_steps):
            state = await generate(state, tool_calls="single")
            if store().get(DIAGNOSIS) is not None or not state.output.message.tool_calls:
                break
        return state

    return solve


def _rule_solver(not_change_when_several: bool) -> Solver:
    async def solve(state: TaskState, generate: Generate) -> TaskState:
        case = _case(state.metadata["case_dir"])
        deploys = case.store.list_deploys()
        # The rule reads the commits under test, and the transcript shows it as the one
        # tool call it is. No model is called.
        call = ToolCall(id="rule-1", function="list_deploys", arguments={})
        state.messages.append(ChatMessageAssistant(content="", tool_calls=[call]))
        state.messages.append(
            ChatMessageTool(content=_dump(deploys), tool_call_id=call.id, function=call.function)
        )
        if not deploys:
            return state  # nothing to cite: no answer
        head = deploys[-1]
        if not_change_when_several and len(deploys) > 1:
            category = Category.INFRASTRUCTURE
            summary = f"{len(deploys)} commits are under test, so the rule says none caused it."
            action = "Re-run the failed jobs."
        else:
            category = Category.BAD_CODE_DEPLOY
            summary = f"The rule blames the newest commit under test, {head.id}."
            action = f"Fix or revert {head.id}."
        store().set(
            DIAGNOSIS,
            Diagnosis(
                category=category,
                service=head.service,
                summary=summary,
                evidence=[head.id],
                recommended_action=action,
                confidence=0.5,
            ).model_dump(mode="json"),
        )
        return state

    return solve


@solver
def head_commit() -> Solver:
    """Baseline: always blame the newest commit under test."""
    return _rule_solver(not_change_when_several=False)


@solver
def commit_count() -> Solver:
    """Baseline: "not caused by the change" when more than one commit is under test,
    otherwise blame the newest commit. It reads no log line."""
    return _rule_solver(not_change_when_several=True)


# --- scorer and metrics ---


def _class_accuracy(scores: list[SampleScore], truth_class: TruthClass) -> float:
    values = [
        s.score.as_float()
        for s in scores
        if (s.sample_metadata or {}).get("truth_class") == truth_class
    ]
    return sum(values) / len(values) if values else float("nan")


@metric
def change_accuracy() -> Metric:
    """Pass rate on cases a commit under test caused."""

    def compute(scores: list[SampleScore]) -> float:
        return _class_accuracy(scores, "change")

    return compute


@metric
def not_change_accuracy() -> Metric:
    """Pass rate on cases the change did not cause."""

    def compute(scores: list[SampleScore]) -> float:
        return _class_accuracy(scores, "not_change")

    return compute


@metric
def balanced_accuracy() -> Metric:
    """The mean of the two per-class pass rates."""

    def compute(scores: list[SampleScore]) -> float:
        return (_class_accuracy(scores, "change") + _class_accuracy(scores, "not_change")) / 2

    return compute


def run_result(state: TaskState) -> RunResult[Diagnosis]:
    """The Inspect transcript as the run record `grade` reads: every tool call the
    transcript holds, and the submitted diagnosis if it is a valid one."""
    calls = [
        RecordedCall(
            step=step, tool_use_id=c.id, name=c.function, args=dict(c.arguments), gated=False
        )
        for step, message in enumerate(state.messages)
        if isinstance(message, ChatMessageAssistant)
        for c in message.tool_calls or []
    ]
    answer, note = None, ""
    submitted = state.store.get(DIAGNOSIS)
    if submitted is not None:
        try:
            answer = Diagnosis.model_validate(submitted)
        except ValidationError as e:
            note = f"invalid diagnosis: {e.error_count()} error(s)"
    return RunResult[Diagnosis](
        run_id=f"inspect-{state.sample_id}-{state.epoch}",
        agent="investigator",
        outcome=Outcome.ANSWERED if answer else Outcome.NO_ANSWER,
        answer=answer,
        steps=sum(isinstance(m, ChatMessageAssistant) for m in state.messages),
        tool_calls=calls,
        cost_usd=0.0,
        wall_ms=0.0,
        note=note,
    )


@scorer(metrics=[change_accuracy(), not_change_accuracy(), balanced_accuracy(), accuracy()])
def rootcause_grade(mode: str = "model") -> Scorer:
    """1 when `application.evals.grade` passes the run, else 0. The grade's own fields go
    in the score's metadata, so a log can be split the way the sweep reports are."""

    async def score(state: TaskState, target: Target) -> Score:
        case = _case(state.metadata["case_dir"])
        result = run_result(state)
        g = grade(case, result, provider=PROVIDER, mode=mode, tool_calls=len(result.tool_calls))
        return Score(
            value=1.0 if g.passed else 0.0,
            answer=result.answer.category.value if result.answer else None,
            explanation=json.dumps(
                {
                    "outcome": g.outcome.value,
                    "class_ok": g.class_ok,
                    "commit_ok": g.commit_ok,
                    "evidence_valid": g.evidence_valid,
                    "invented_evidence": g.invented_evidence,
                    "tool_calls": g.tool_calls,
                }
            ),
            metadata=g.model_dump(mode="json"),
        )

    return score


@task
def ci_benchmark(
    split: Literal["dev", "test"] = "test",
    root: str = "benchmarks/ci",
    baseline: Baseline | None = None,
    max_steps: int = 15,
) -> Task:
    """Did the change break the build? 168 failed pull-request runs, split by repository.

    Args:
        split: `dev` (51 cases, for tuning) or `test` (117 held-out cases).
        root: The benchmark directory, holding `dev/` and `test/`.
        baseline: `head-commit` or `commit-count` to run a free rule baseline with no
            model call. Leave unset to run the model named with --model.
        max_steps: The most model turns per case.
    """
    solvers: dict[Baseline, Solver] = {"head-commit": head_commit(), "commit-count": commit_count()}
    if baseline is not None and baseline not in solvers:
        raise ValueError(f"baseline must be one of {sorted(solvers)}, not {baseline!r}")
    return Task(
        dataset=samples(resolve_root(root), split),
        solver=solvers[baseline] if baseline else investigate(max_steps),
        scorer=rootcause_grade(mode=baseline or "model"),
        name=f"ci_benchmark_{split}" + (f"_{baseline}" if baseline else ""),
        metadata={"split": split, "baseline": baseline, "grader": "rootcause.application.evals"},
    )
