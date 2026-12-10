"""The live ladder, the backfill guards and the live numbers: the ladder climbs only on
the pre-registered lint, the daily cap stops spend, benchmark runs are never triaged,
and every live number carries its n."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from conftest import SCENARIOS
from test_monitor import NOW, SHA, FakeGh

from rootcause.adapters import monitor_ledger as ledger_io
from rootcause.adapters.claude_code import ClaudeCodeHarness
from rootcause.adapters.fixtures import load_case
from rootcause.adapters.sqlite_events import SqliteEventLog
from rootcause.application.ci_brief import CITE_BRIEF
from rootcause.application.dashboard import dashboard_html
from rootcause.application.live import commit_count_correct, summarize
from rootcause.application.monitor import LiveLabel, LiveVerdict, Scored, join
from rootcause.composition import (
    LadderEngine,
    benchmark_runs,
    ladder_triage,
    monitor_pass,
)
from rootcause.domain.scenario import Case, TruthClass
from rootcause.domain.store import TelemetryStore

ROOT = Path(__file__).resolve().parent.parent
CASE = SCENARIOS / "023-sous-readme-table"  # a real CI failure where no rule fires


def stream(answer: dict, cost: float, model: str = "claude-test") -> list[str]:
    """The smallest Claude Code stream the harness reads: one tool call, then the answer."""
    call = {
        "type": "assistant",
        "message": {
            "id": "m1",
            "model": model,
            "content": [
                {
                    "type": "tool_use",
                    "id": "t1",
                    "name": "mcp__telemetry__list_deploys",
                    "input": {},
                }
            ],
        },
    }
    result = {
        "type": "user",
        "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "[]"}]},
    }
    final = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "num_turns": 2,
        "total_cost_usd": cost,
        "usage": {"input_tokens": 1, "output_tokens": 1},
        "structured_output": answer,
    }
    return [json.dumps(call), json.dumps(result), json.dumps(final)]


def answer(category: str, evidence: list[str]) -> dict:
    return {
        "category": category,
        "service": "ci",
        "summary": "test answer",
        "evidence": evidence,
        "recommended_action": "n/a",
        "confidence": 0.8,
    }


def harness(model: str, reply: dict, cost: float, seen: list[str]) -> ClaudeCodeHarness:
    async def spawn(cmd: list[str], cwd: Path) -> list[str]:
        seen.append(model)
        assert cmd[cmd.index("--system-prompt") + 1] == CITE_BRIEF
        return stream(reply, cost, model=f"{model}-20261201")  # the id the response reports

    return ClaudeCodeHarness(model=model, spawn=spawn)


def first_commit() -> str:
    return load_case(CASE).store.list_deploys()[0].id


def test_the_ladder_brief_is_the_brief_the_held_out_sweep_ran():
    assert CITE_BRIEF == (ROOT / "sweeps" / "briefs" / "ci-cite-commit.txt").read_text()


async def test_a_cheap_answer_that_names_a_commit_stays_on_the_cheap_rung():
    seen: list[str] = []
    ladder = LadderEngine(
        harness("cheap", answer("bad_code_deploy", [first_commit()]), 0.01, seen),
        harness("strong", answer("bad_code_deploy", [first_commit()]), 0.2, seen),
    )
    step = await ladder_triage(load_case(CASE), ladder, events=SqliteEventLog(), budget_usd=1.0)
    assert step.rung == "cheap" and seen == ["cheap"] and step.triggers == []
    assert step.result.cost_usd == 0.01 and ladder.name == "ladder:cheap>strong"


async def test_a_change_answer_with_no_commit_climbs_and_costs_both_rungs():
    seen: list[str] = []
    ladder = LadderEngine(
        harness("cheap", answer("bad_code_deploy", ["log-0001"]), 0.01, seen),
        harness("strong", answer("bad_code_deploy", [first_commit()]), 0.2, seen),
    )
    step = await ladder_triage(load_case(CASE), ladder, events=SqliteEventLog(), budget_usd=1.0)
    assert step.rung == "strong" and seen == ["cheap", "strong"]
    assert step.triggers == ["change_without_commit"]
    assert step.result.cost_usd == 0.21
    assert step.rung_costs == {"rules": 0.0, "cheap": 0.01, "strong": 0.2}


async def test_the_strong_rung_is_skipped_when_the_cheap_rung_spent_the_budget():
    seen: list[str] = []
    ladder = LadderEngine(
        harness("cheap", answer("bad_code_deploy", ["log-0001"]), 0.5, seen),
        harness("strong", answer("bad_code_deploy", [first_commit()]), 0.2, seen),
    )
    step = await ladder_triage(load_case(CASE), ladder, events=SqliteEventLog(), budget_usd=0.5)
    assert step.rung == "cheap" and seen == ["cheap"] and "budget" in step.result.note


async def test_no_escalation_when_no_commit_is_under_test():
    """Deviation D1: on a break with no commit under test the lint always fires, and the
    strong model cannot name a commit either."""
    seen: list[str] = []
    ladder = LadderEngine(
        harness("cheap", answer("bad_code_deploy", ["log-0001"]), 0.01, seen),
        harness("strong", answer("bad_code_deploy", ["log-0001"]), 0.2, seen),
    )
    case = load_case(CASE)
    s = case.store
    empty = Case(case.scenario, TelemetryStore(s.logs, s.metrics, s.spans, []))
    step = await ladder_triage(empty, ladder, events=SqliteEventLog(), budget_usd=1.0)
    assert step.rung == "cheap" and seen == ["cheap"] and "no commit" in step.result.note


async def test_the_monitor_records_rung_cost_and_commit_count(tmp_path: Path):
    path = tmp_path / "ledger.jsonl"
    seen: list[str] = []
    ladder = LadderEngine(
        harness("cheap", answer("bad_code_deploy", ["log-0001"]), 0.01, seen),
        harness("strong", answer("bad_code_deploy", [first_commit()]), 0.2, seen),
    )
    await monitor_pass(
        "o/r", path, ladder, since="2026-11-01", now=NOW, gh=FakeGh(False, []), daily_cap_usd=1
    )
    (v,), _ = ledger_io.read(path)
    assert v.provider == "ladder:cheap>strong" and v.rung == "strong"
    assert v.cost_usd == 0.21 and v.n_commits is not None and v.head_commit
    assert v.stamp is not None and v.stamp.brief_hash and v.stamp.rules_hash
    assert v.stamp.models == {"cheap": ["cheap-20261201"], "strong": ["strong-20261201"]}


async def test_the_daily_cap_stops_new_triage(tmp_path: Path):
    path = tmp_path / "ledger.jsonl"
    ledger_io.append(
        path,
        [
            LiveVerdict(
                repo="o/r", run_id=99, provider="rules", failed_at=NOW, triaged_at=NOW,
                outcome="answered", cost_usd=1.5,
            )
        ],
    )  # fmt: skip
    from rootcause.adapters.rules import RulesEngine

    done = await monitor_pass(
        "o/r", path, RulesEngine(), since="2026-11-01", now=NOW, gh=FakeGh(False, []),
        daily_cap_usd=1.0,
    )  # fmt: skip
    assert done.triaged == 0 and done.skipped == {"daily spend cap reached": 1}


async def test_benchmark_runs_are_never_triaged(tmp_path: Path):
    from rootcause.adapters.rules import RulesEngine

    gh = FakeGh(False, [])
    done = await monitor_pass(
        "o/r", tmp_path / "l.jsonl", RulesEngine(), since="2026-11-01", now=NOW, gh=gh,
        exclude=frozenset({("o/r", 2)}),
    )  # fmt: skip
    assert done.triaged == 0 and gh.fetched == 0


def test_every_benchmark_case_is_in_the_exclusion_list():
    runs = benchmark_runs(ROOT / "benchmarks" / "ci" / "labels.csv")
    assert len(runs) == 168
    assert ("vega/altair", 35669720079) in runs


def scored(
    cls: TruthClass, commit: str | None, label: TruthClass, guilty: str | None, n: int, head: str
) -> Scored:
    v = LiveVerdict(
        repo="o/r", run_id=1, provider="p", failed_at=NOW - timedelta(days=20), triaged_at=NOW,
        outcome="answered", truth_class=cls, commit=commit, n_commits=n, head_commit=head,
        cost_usd=0.02,
    )  # fmt: skip
    lab = LiveLabel(
        repo="o/r", run_id=1, labelled_at=NOW, truth_class=label, commit=guilty, reason="t"
    )
    return Scored(verdict=v, label=lab)


def test_the_commit_count_rule_blames_the_head_alone_and_calls_many_commits_not_change():
    assert commit_count_correct(scored("change", None, "not_change", None, 3, "aaaaaaa"))
    assert commit_count_correct(scored("change", None, "change", SHA, 1, SHA[:10]))
    assert not commit_count_correct(scored("change", None, "change", SHA, 1, "bbbbbbbbbb"))
    assert not commit_count_correct(scored("change", None, "change", SHA, 2, SHA[:10]))


def test_live_numbers_carry_their_n_and_an_interval():
    verdicts, labels = [], []
    for i in range(30):
        verdicts.append(
            LiveVerdict(
                repo="o/r", run_id=i, provider="p", failed_at=NOW - timedelta(days=20),
                triaged_at=NOW, outcome="answered", truth_class="not_change", cost_usd=0.01,
                n_commits=1, head_commit=SHA[:10],
            )
        )  # fmt: skip
        labels.append(
            LiveLabel(
                repo="o/r", run_id=i, labelled_at=NOW,
                truth_class="not_change" if i < 24 else "change",
                commit=None if i < 24 else SHA, reason="t",
            )
        )  # fmt: skip
    s = summarize(join(verdicts, labels), provider="p", now=NOW, draws=500)
    assert (s.precision.k, s.precision.n) == (24, 30)
    assert s.precision.low is not None and s.precision.low < 0.8 < (s.precision.high or 0)
    assert s.cost_per_correct.n == 30 and s.cost_per_correct.value == 0.3 / 24
    assert s.rule.n == 30 and (s.rule.provider_correct, s.rule.rule_correct) == (24, 6)
    page = dashboard_html([s], datetime(2026, 12, 5, tzinfo=UTC))
    assert "24 of 30" in page and "<script" not in page


def test_an_empty_ledger_gives_n_a_not_zero():
    s = summarize([], provider="p", now=NOW)
    assert s.precision.n == 0 and s.precision.value is None
    assert "n/a" in dashboard_html([s], NOW)
