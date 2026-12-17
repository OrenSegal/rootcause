"""`rootcause resume` against a real kill: a child process is SIGKILLed inside a gated
call after a read-only call was logged, and the CLI, in a fresh process, finishes the run.

The executor trusts only the caller's read-only list, so the interrupted rollback is reported
unknown on resume rather than repeated. The same path is covered at loop level by
test_resume_kill.py."""

import asyncio
import json
import signal
import sqlite3
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, ClassVar

from conftest import SCENARIOS, Scripted, call, make_loop

from rootcause.adapters.fixtures import load_case
from rootcause.adapters.sqlite_events import SqliteEventLog
from rootcause.application.executor import ExecSettings
from rootcause.application.investigator import investigator_spec
from rootcause.application.ports import ToolResult
from rootcause.composition import telemetry_tools

SCENARIO = "001-checkout-pool-config"


@dataclass
class Rollback:
    """Stands in for rollback_deploy: records the side effect on disk, then hangs."""

    effects: Path
    name: str = "rollback_deploy"
    read_only: bool = False
    idempotent: bool = False
    definition: ClassVar[dict[str, Any]] = {
        "name": "rollback_deploy",
        "description": "",
        "input_schema": {"type": "object"},
    }

    async def invoke(self, args: dict[str, Any]) -> ToolResult:
        with self.effects.open("a") as f:
            f.write("rolled back\n")
        await asyncio.sleep(600)
        return ToolResult("done")


async def _child(log: str, effects: str) -> None:
    case = load_case(SCENARIOS / SCENARIO)
    deploy = case.store.list_deploys(None, None, None)[0].id
    turn = {
        "content": [
            call("query_logs", {"service": case.scenario.alert.service, "level": "error"}, "a"),
            call("rollback_deploy", {"deploy_id": deploy, "reason": "x"}, "b"),
        ]
    }
    loop = make_loop(
        Scripted([turn]),
        approve=True,
        events=SqliteEventLog(log),
        settings=ExecSettings(timeout_s=600),
    )
    async with telemetry_tools(case.store) as tools:
        tools = [t for t in tools if t.name != "rollback_deploy"] + [Rollback(Path(effects))]
        await loop.run(
            investigator_spec(), case.scenario.alert.render(), tools, scenario_id=SCENARIO
        )


def _logged(log: Path, kind: str) -> list[dict[str, Any]]:
    try:
        db = sqlite3.connect(log)
        rows = db.execute("select payload from events where kind = ?", (kind,)).fetchall()
        db.close()
    except sqlite3.OperationalError:  # the child is mid-write or has not made the tables yet
        return []
    return [json.loads(p) for (p,) in rows]


async def test_the_resume_command_finishes_a_killed_run_without_repeating_it(tmp_path):
    log, effects = tmp_path / "runs.sqlite", tmp_path / "effects"
    child = await asyncio.create_subprocess_exec(sys.executable, __file__, str(log), str(effects))
    try:
        deadline = time.monotonic() + 120
        while not (effects.exists() and _logged(log, "tool_call")):
            assert child.returncode is None, "child exited early"
            assert time.monotonic() < deadline, "child never logged a tool call"
            await asyncio.sleep(0.05)
    finally:
        if child.returncode is None:
            child.send_signal(signal.SIGKILL)
        await child.wait()
    assert child.returncode == -signal.SIGKILL
    assert [c["call"]["tool_use_id"] for c in _logged(log, "tool_call")] == ["a"]
    run_id = SqliteEventLog(log).db.execute("select run_id from runs").fetchone()[0]

    cli = "from rootcause.interfaces.cli import app; app()"
    proc = await asyncio.create_subprocess_exec(
        sys.executable, "-c", cli, "resume", run_id, "--scenarios", str(SCENARIOS),
        "--runlog", str(log), "--approve", "--json",
        stdout=asyncio.subprocess.PIPE,
    )  # fmt: skip
    out, _ = await proc.communicate()
    assert proc.returncode == 0, out.decode()

    calls = {c["call"]["tool_use_id"]: c["call"] for c in _logged(log, "tool_call")}
    assert list(calls) == ["a", "b"]  # "a" was reused: it is not logged a second time
    assert effects.read_text() == "rolled back\n"  # the child's stand-in ran once, in the child
    # The interrupted rollback has an intent row and no result: it is reported to the model as
    # outcome unknown, never re-run, whatever the server's idempotency hint says.
    assert calls["b"]["recovered"] and calls["b"]["is_error"] and calls["b"]["attempts"] == 0
    assert json.loads(out)["result"]["outcome"] == "answered"


if __name__ == "__main__":
    asyncio.run(_child(sys.argv[1], sys.argv[2]))
