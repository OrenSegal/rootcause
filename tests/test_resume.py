"""A run that crashes can be resumed from its event log: same history, no tool run
twice, and a side effect of unknown outcome reported instead of repeated."""

from dataclasses import dataclass, replace
from typing import Any

import pytest
from conftest import Scripted, call, make_loop

from rootcause.adapters.sqlite_events import SqliteEventLog
from rootcause.application.investigator import investigator_spec
from rootcause.application.orchestrator import DispatchWorkers, orchestrator_spec
from rootcause.application.ports import ToolResult
from rootcause.domain.answers import Outcome

DIAGNOSIS = {
    "category": "config_change",
    "service": "checkout",
    "summary": "x",
    "evidence": ["d-1042"],
    "recommended_action": "x",
    "confidence": 0.5,
}


class Crash(BaseException):
    """Stands in for the process dying: not an Exception, so nothing catches it."""


@dataclass
class CountingTool:
    name: str
    read_only: bool = True
    idempotent: bool = True
    crash_after_effect: bool = False
    calls: int = 0
    text: str = "ok"

    @property
    def definition(self) -> dict[str, Any]:
        return {"name": self.name, "description": "", "input_schema": {"type": "object"}}

    async def invoke(self, args: dict[str, Any]) -> ToolResult:
        self.calls += 1
        if self.crash_after_effect and self.calls == 1:
            raise Crash
        return ToolResult(f"{self.name} {self.text}")


def spec():
    # Stub tools return no telemetry ids, so nothing could be cited; the grounding
    # check is covered in test_loop.py.
    return replace(investigator_spec(max_steps=10), require_grounded_evidence=False)


async def test_resume_after_a_crash_in_the_model_call_replays_the_same_history():
    events = SqliteEventLog()
    logs = CountingTool("query_logs")
    first = Scripted(
        [
            {"content": [call("query_logs", {}, "a")]},
            {"content": [call("query_logs", {}, "b")]},
            Crash(),
        ]
    )
    with pytest.raises(Crash):
        await make_loop(first, events=events).run(spec(), "ALERT", [logs], scenario_id="s")
    (run_id,) = [r for r in _run_ids(events)]

    second = Scripted([{"content": [call("submit_diagnosis", DIAGNOSIS, "c")]}])
    result = await make_loop(second, events=events).resume(run_id, spec(), [logs])

    assert result.outcome is Outcome.ANSWERED
    assert second.seen[0] == first.seen[2]  # identical history at the point of the crash
    assert logs.calls == 2  # nothing re-run
    assert result.steps == 3


async def test_crash_between_side_effect_and_log_is_not_repeated():
    events = SqliteEventLog()
    page = CountingTool("page_oncall", read_only=False, idempotent=False, crash_after_effect=True)
    first = Scripted([{"content": [call("page_oncall", {}, "a")]}])
    with pytest.raises(Crash):
        await make_loop(first, approve=True, events=events).run(
            spec(), "ALERT", [page], scenario_id="s"
        )
    (run_id,) = _run_ids(events)

    second = Scripted([{"content": [call("submit_diagnosis", DIAGNOSIS, "b")]}])
    result = await make_loop(second, approve=True, events=events).resume(run_id, spec(), [page])

    assert page.calls == 1  # at most once
    unknown = second.seen[0][-1]["content"][0]
    assert unknown["is_error"] and "outcome is unknown" in unknown["content"]
    assert result.outcome is Outcome.ANSWERED


async def test_tools_that_finished_before_a_mid_turn_crash_are_not_rerun():
    events = SqliteEventLog()
    logs = CountingTool("query_logs")
    page = CountingTool("page_oncall", read_only=False, idempotent=False, crash_after_effect=True)
    first = Scripted([{"content": [call("query_logs", {}, "a"), call("page_oncall", {}, "b")]}])
    with pytest.raises(Crash):
        await make_loop(first, approve=True, events=events).run(
            spec(), "ALERT", [logs, page], scenario_id="s"
        )
    (run_id,) = _run_ids(events)

    second = Scripted([{"content": [call("submit_diagnosis", DIAGNOSIS, "c")]}])
    await make_loop(second, approve=True, events=events).resume(run_id, spec(), [logs, page])

    assert logs.calls == 1 and page.calls == 1
    reused, unknown = second.seen[0][-1]["content"]
    assert reused["content"] == "query_logs ok"
    assert "outcome is unknown" in unknown["content"]


async def test_crash_before_an_idempotent_tool_finishes_reruns_it():
    events = SqliteEventLog()
    flaky = CountingTool("query_logs", crash_after_effect=True)
    first = Scripted([{"content": [call("query_logs", {}, "a")]}])
    with pytest.raises(Crash):
        await make_loop(first, events=events).run(spec(), "ALERT", [flaky], scenario_id="s")
    (run_id,) = _run_ids(events)

    second = Scripted([{"content": [call("submit_diagnosis", DIAGNOSIS, "b")]}])
    await make_loop(second, events=events).resume(run_id, spec(), [flaky])

    assert flaky.calls == 2  # read-only: safe to run again
    assert second.seen[0][-1]["content"][0]["content"] == "query_logs ok"


async def test_resumed_run_counts_what_was_already_spent():
    events = SqliteEventLog()
    tool = CountingTool("query_logs")
    turn = {
        "content": [call("query_logs", {}, "a")],
        "usage": {"input_tokens": 0, "output_tokens": 30_000},
    }
    first = Scripted([turn, Crash()])  # $0.60 on Opus 5.5, then crash
    with pytest.raises(Crash):
        await make_loop(first, events=events, budget=1.0).run(spec(), "A", [tool], scenario_id="s")
    (run_id,) = _run_ids(events)

    second = Scripted([turn, turn])
    result = await make_loop(second, events=events, budget=1.0).resume(run_id, spec(), [tool])
    assert result.outcome is Outcome.BUDGET_EXCEEDED
    assert len(second.seen) == 1


async def test_evidence_from_a_recovered_result_is_grounded():
    """The crash lands before the turn's results reach the transcript, so the logged
    result is the only record of what the model may cite."""
    events = SqliteEventLog()
    logs = CountingTool("query_logs", text="saw d-1042")
    page = CountingTool("page_oncall", read_only=False, idempotent=False, crash_after_effect=True)
    grounded = investigator_spec(max_steps=10)
    first = Scripted([{"content": [call("query_logs", {}, "a"), call("page_oncall", {}, "b")]}])
    with pytest.raises(Crash):
        await make_loop(first, approve=True, events=events).run(
            grounded, "ALERT", [logs, page], scenario_id="s"
        )
    (run_id,) = _run_ids(events)

    second = Scripted([{"content": [call("submit_diagnosis", DIAGNOSIS, "c")]}])
    result = await make_loop(second, approve=True, events=events).resume(
        run_id, grounded, [logs, page]
    )
    assert result.outcome is Outcome.ANSWERED
    assert result.answer is not None and result.answer.evidence == ["d-1042"]


FINDINGS = {"summary": "x", "evidence": [], "suspected_service": "x", "confidence": 0.5}
PRICEY = {"input_tokens": 0, "output_tokens": 40_000}  # $0.80 on Opus 5.5


@pytest.mark.parametrize(
    "worker_turn",
    [
        pytest.param(call("submit_findings", FINDINGS, "w"), id="finished-worker"),
        pytest.param(call("list_deploys", {}, "w"), id="worker-killed-before-its-outcome"),
    ],
)
async def test_resumed_budget_counts_worker_spend(worker_turn):
    events = SqliteEventLog()
    deploys = CountingTool("list_deploys")
    dispatch = call("dispatch_workers", {"tasks": [{"role": "changes", "question": "q"}]}, "d")
    first = Scripted(
        [{"content": [dispatch]}, {"content": [worker_turn], "usage": PRICEY}, Crash()]
    )
    loop = make_loop(first, events=events, budget=1.0)
    tools = [deploys, DispatchWorkers(loop, [deploys], scenario_id="s")]
    with pytest.raises(Crash):
        await loop.run(orchestrator_spec(), "A", tools, scenario_id="s")
    (run_id, _worker) = _run_ids(events)

    second = Scripted([{"content": [call("submit_diagnosis", DIAGNOSIS, "x")]}])
    again = make_loop(second, events=events, budget=0.5)
    tools = [deploys, DispatchWorkers(again, [deploys], scenario_id="s")]
    result = await again.resume(run_id, orchestrator_spec(), tools)
    assert result.outcome is Outcome.BUDGET_EXCEEDED
    assert again.budget.spent_usd > 0.8
    assert second.seen == []


async def test_a_finished_run_cannot_be_resumed():
    events = SqliteEventLog()
    done = Scripted([{"content": [call("submit_diagnosis", DIAGNOSIS, "a")]}])
    result = await make_loop(done, events=events).run(spec(), "A", [], scenario_id="s")
    with pytest.raises(ValueError, match="already finished"):
        await make_loop(done, events=events).resume(result.run_id, spec(), [])


def _run_ids(events: SqliteEventLog) -> list[str]:
    return [row[0] for row in events.db.execute("select run_id from runs order by run_id")]


def _rewrite_usage(events: SqliteEventLog, usage: dict[str, Any]) -> None:
    """Replace every logged usage payload, as an older (or newer) writer would have shaped it."""
    import json

    rows = events.db.execute("select run_id, seq, payload from events where kind = 'assistant'")
    for run_id, seq, payload in rows.fetchall():
        body = json.loads(payload)
        body["usage"] = usage
        events.db.execute(
            "update events set payload = ? where run_id = ? and seq = ?",
            (json.dumps(body), run_id, seq),
        )
    events.db.commit()


async def _crashed_run() -> tuple[SqliteEventLog, str, CountingTool]:
    events = SqliteEventLog()
    tool = CountingTool("query_logs")
    first = Scripted([{"content": [call("query_logs", {}, "a")]}, Crash()])
    with pytest.raises(Crash):
        await make_loop(first, events=events).run(spec(), "ALERT", [tool], scenario_id="s")
    (run_id,) = _run_ids(events)
    return events, run_id, tool


@pytest.mark.parametrize(
    "usage",
    [
        pytest.param({"input_tokens": 10, "output_tokens": 5}, id="before-cache-fields"),
        pytest.param(
            {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": None},
            id="null-cache-field",
        ),
        pytest.param(
            {"input_tokens": 10, "output_tokens": 5, "field_from_a_newer_sdk": {"x": 1}},
            id="unknown-extra-field",
        ),
    ],
)
async def test_a_log_with_an_older_or_newer_usage_shape_still_resumes(usage):
    events, run_id, tool = await _crashed_run()
    _rewrite_usage(events, usage)
    second = Scripted([{"content": [call("submit_diagnosis", DIAGNOSIS, "b")]}])
    result = await make_loop(second, events=events).resume(run_id, spec(), [tool])
    assert result.outcome is Outcome.ANSWERED


async def test_a_usage_payload_missing_its_token_counts_fails_resume_loudly():
    """Documented failure mode: BetaUsage requires input and output tokens, so a log whose
    usage lost them cannot be replayed. Resume raises ValidationError rather than guessing."""
    from pydantic import ValidationError

    events, run_id, tool = await _crashed_run()
    _rewrite_usage(events, {"cache_read_input_tokens": 3})
    second = Scripted([{"content": [call("submit_diagnosis", DIAGNOSIS, "b")]}])
    with pytest.raises(ValidationError):
        await make_loop(second, events=events).resume(run_id, spec(), [tool])
