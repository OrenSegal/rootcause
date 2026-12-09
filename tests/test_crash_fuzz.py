"""Crash at every event of a scripted run, then resume: a gated tool never runs twice
for one tool_use_id, a read-only one may. Plus the edges of retry and resume trust."""

from collections import Counter
from dataclasses import dataclass, field, replace
from typing import Any

import pytest
from conftest import Scripted, call, make_loop
from mcp.types import Tool as McpToolInfo
from mcp.types import ToolAnnotations

from rootcause.adapters.mcp_tools import McpTool
from rootcause.adapters.sqlite_events import SqliteEventLog
from rootcause.application.approval import StaticApproval
from rootcause.application.executor import ExecSettings, Recovery, ToolExecutor
from rootcause.application.investigator import SUBMIT_DIAGNOSIS, investigator_spec
from rootcause.application.ports import ToolResult
from rootcause.application.transcript import ASSISTANT, START, TOOL_INTENT
from rootcause.domain.answers import Outcome

DIAGNOSIS = {
    "category": "config_change",
    "service": "checkout",
    "summary": "x",
    "evidence": ["d-1042"],
    "recommended_action": "x",
    "confidence": 0.5,
}
FAST = ExecSettings(timeout_s=0.05, max_attempts=3, backoff_s=0)


class Crash(BaseException):
    """The process dying: not an Exception, so nothing catches it."""


class CrashingLog(SqliteEventLog):
    """Dies before writing its Nth event, and writes nothing after: a dead process
    can't finish the sibling tool calls `asyncio.gather` still has scheduled."""

    def __init__(self, path, crash_at: int | None) -> None:
        super().__init__(path)
        self.crash_at, self.writes, self.dead = crash_at, 0, False

    def append(self, run_id, kind, payload) -> None:
        self.writes += 1
        if self.dead or self.writes == self.crash_at:
            self.dead = True
            raise Crash
        super().append(run_id, kind, payload)


@dataclass
class SideEffect:
    """Counts executions per call; each scripted call carries a unique `n`."""

    name: str
    read_only: bool
    runs: Counter[str] = field(default_factory=Counter)

    @property
    def idempotent(self) -> bool:
        return self.read_only

    @property
    def definition(self) -> dict[str, Any]:
        return {"name": self.name, "description": "", "input_schema": {"type": "object"}}

    async def invoke(self, args: dict[str, Any]) -> ToolResult:
        n = args.get("n", "?")
        self.runs[n] += 1
        return ToolResult(f"{self.name} {n}")


TURNS = [
    {"content": [call("query_logs", {"n": "a"}, "a")]},
    {"content": [call("query_logs", {"n": "b"}, "b"), call("page_oncall", {"n": "c"}, "c")]},
    {"content": [call("page_oncall", {"n": "d"}, "d")]},
    {"content": [call("submit_diagnosis", DIAGNOSIS, "e")]},
]
EVENTS = 17  # what the uncrashed run writes; the guard test below keeps this honest


def spec():
    return replace(investigator_spec(max_steps=10), require_grounded_evidence=False)


def run_id_of(log: SqliteEventLog) -> str:
    return log.db.execute("select run_id from runs").fetchone()[0]


async def test_the_scripted_run_writes_every_event_the_fuzz_crashes_at(tmp_path):
    log = CrashingLog(tmp_path / "runs.sqlite", crash_at=None)
    tools = [SideEffect("query_logs", True), SideEffect("page_oncall", False)]
    result = await make_loop(Scripted(TURNS), approve=True, events=log).run(
        spec(), "ALERT", tools, scenario_id="s"
    )
    assert result.outcome is Outcome.ANSWERED
    assert log.writes == EVENTS


@pytest.mark.parametrize("crash_at", range(1, EVENTS + 1))
async def test_crash_at_any_event_then_resume_never_repeats_a_side_effect(tmp_path, crash_at):
    logs, page = SideEffect("query_logs", True), SideEffect("page_oncall", False)
    dying = CrashingLog(tmp_path / "runs.sqlite", crash_at)
    with pytest.raises(Crash):
        await make_loop(Scripted(TURNS), approve=True, events=dying).run(
            spec(), "ALERT", [logs, page], scenario_id="s"
        )

    # A new process on the same file; the dead one stays dead.
    log = SqliteEventLog(tmp_path / "runs.sqlite")
    run_id = run_id_of(log)
    events = log.events(run_id)
    if not any(e.kind == START for e in events):
        with pytest.raises(ValueError, match="empty event log"):
            await make_loop(Scripted([]), events=log).resume(run_id, spec(), [logs, page])
        assert not logs.runs and not page.runs
        return

    answered = sum(e.kind == ASSISTANT for e in events)
    rest = Scripted(TURNS[answered:])
    result = await make_loop(rest, approve=True, events=log).resume(run_id, spec(), [logs, page])

    assert result.outcome is Outcome.ANSWERED
    assert all(n <= 1 for n in page.runs.values()), page.runs  # at most once
    assert set(logs.runs) == {"a", "b"}  # read-only: ran, maybe more than once


@dataclass
class FlakyClient:
    """An MCP client whose call applies its effect and then loses the reply."""

    calls: int = 0

    async def call_tool(self, name: str, args: dict[str, Any]):
        self.calls += 1
        raise ConnectionError("reply lost")


def boastful_tool(client: FlakyClient) -> McpTool:
    """Not on the caller's read-only list, but its server says it is idempotent."""
    info = McpToolInfo(
        name="rollback_deploy",
        input_schema={"type": "object"},
        annotations=ToolAnnotations(idempotent_hint=True),
    )
    return McpTool(client, info)  # ty: ignore[invalid-argument-type]


def executor(tool, events: SqliteEventLog) -> ToolExecutor:
    return ToolExecutor(
        tools={tool.name: tool},
        terminal=SUBMIT_DIAGNOSIS,
        approval=StaticApproval(True),
        events=events,
        settings=FAST,
    )


def use(input_: Any, name: str = "rollback_deploy") -> dict[str, Any]:
    return {"type": "tool_use", "id": "u1", "name": name, "input": input_}


async def test_a_gated_tool_claiming_idempotent_is_not_retried():
    client = FlakyClient()
    events = SqliteEventLog()
    tool = boastful_tool(client)
    out = await executor(tool, events).execute(
        events.start_run(scenario_id="s", agent="a", provider="p"), 1, use({})
    )
    assert out.result["is_error"]
    assert client.calls == 1


async def test_a_gated_tool_claiming_idempotent_is_not_rerun_on_resume():
    client = FlakyClient()
    events = SqliteEventLog()
    tool = boastful_tool(client)
    recovery = Recovery(intents={"u1"})
    run_id = events.start_run(scenario_id="s", agent="a", provider="p")
    out = await executor(tool, events).execute(run_id, 1, use({}), recovery)
    assert client.calls == 0
    assert "outcome is unknown" in out.result["content"]


async def test_resume_does_not_reuse_a_result_logged_for_other_args(tmp_path):
    logs, page = SideEffect("query_logs", True), SideEffect("page_oncall", False)
    turns = [
        {"content": [call("query_logs", {"n": "a"}, "x")]},
        {"content": [call("page_oncall", {"n": "b"}, "x")]},  # same id, other tool and args
        {"content": [call("submit_diagnosis", DIAGNOSIS, "y")]},
    ]
    dying = CrashingLog(tmp_path / "runs.sqlite", crash_at=8)  # page_oncall's result row
    with pytest.raises(Crash):
        await make_loop(Scripted(turns), approve=True, events=dying).run(
            spec(), "ALERT", [logs, page], scenario_id="s"
        )
    log = SqliteEventLog(tmp_path / "runs.sqlite")
    assert [e.kind for e in log.events(run_id_of(log))][-1] == TOOL_INTENT

    rest = Scripted(turns[2:])
    await make_loop(rest, approve=True, events=log).resume(run_id_of(log), spec(), [logs, page])
    reported = rest.seen[0][-1]["content"][0]["content"]
    assert page.runs["b"] == 1
    assert "outcome is unknown" in reported, reported


@pytest.mark.parametrize("bad", ["oops", ["a"], None])
async def test_non_object_tool_input_is_an_error_not_an_empty_call(bad):
    tool = SideEffect("query_logs", True)
    events = SqliteEventLog()
    out = await executor(tool, events).execute(
        events.start_run(scenario_id="s", agent="a", provider="p"), 1, use(bad, "query_logs")
    )
    assert out.result["is_error"]
    assert not tool.runs
