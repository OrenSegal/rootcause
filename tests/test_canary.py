"""Canaries: the picks are dev-split cases that cover every rule path and both classes, the
rows never reach live numbers, the model rungs respect the daily cap, and the canary check
alerts on an injected regression and stays quiet without one."""

import csv
import random
from datetime import timedelta
from pathlib import Path

from test_live_ladder import answer, harness
from test_monitor import NOW, FakeGh, lab, verdict

from rootcause.adapters import monitor_ledger as ledger_io
from rootcause.adapters.fixtures import load_case
from rootcause.adapters.rules import ABSTAINED, RulesEngine
from rootcause.adapters.sqlite_events import SqliteEventLog
from rootcause.application.canary import CanaryRow, check
from rootcause.application.dashboard import dashboard_html
from rootcause.application.live import summarize
from rootcause.application.triage import RULES, fired_rule, rule_of
from rootcause.composition import (
    CANARIES,
    CANARY_CASES,
    LadderEngine,
    canary_list,
    canary_pass,
    monitor_pass,
    monitor_report,
)

ROOT = Path(__file__).resolve().parent.parent
LABELS = {r["id"]: r for r in csv.DictReader((ROOT / "benchmarks/ci/labels.csv").open())}


def picks() -> list[dict[str, str]]:
    return canary_list(ROOT / CANARIES)


# --- the list -------------------------------------------------------------------------


async def test_canaries_are_dev_cases_that_cover_each_class_and_rule_path():
    rows = picks()
    assert rows and all(LABELS[p["id"]]["split"] == "dev" for p in rows)  # never held out
    assert all(LABELS[p["id"]]["class"] == p["class"] for p in rows)
    assert all(p["reason"].strip() for p in rows)
    paths = {p["rule_path"] for p in rows}
    assert paths == {r.__name__.lstrip("_") for r in RULES} | {"abstain"}
    assert {p["class"] for p in rows} == {"change", "not_change"}
    assert {p["class"] for p in rows if p["rule_path"] == "abstain"} == {"change", "not_change"}
    # The rules give what the list says. A rules change that flips a canary fails here:
    # update the list, with the reason, in the same change.
    for p in rows:
        result = await RulesEngine().investigate(
            load_case(ROOT / CANARY_CASES / p["id"]), events=SqliteEventLog()
        )
        # A rule set to abstain in triage.STATES still names itself in the note.
        held = fired_rule(result.note)
        got = rule_of(result.answer.summary) if result.answer else held or "abstain"
        assert got == p["rule_path"], p["id"]


# --- the check ------------------------------------------------------------------------


def row(case: str, days_ago: float, result: str, *, expected="right", det=True) -> CanaryRow:
    return CanaryRow.model_validate(
        {"case_id": case, "provider": "rules", "ran_at": NOW - timedelta(days=days_ago),
         "expected": expected, "result": result, "deterministic": det}
    )  # fmt: skip


def state(rows: list[CanaryRow]) -> str:
    return check(rows, provider="rules", now=NOW).status


def test_no_history_or_a_skipped_day_is_insufficient_not_ok():
    assert state([]) == "insufficient"
    assert state([row("a", 0, "right")]) == "insufficient"  # first run
    assert state([row("a", 3, "right"), row("a", 2, "right")]) == "insufficient"  # stale


def test_one_flip_on_the_rules_alerts_and_clears_when_fixed():
    assert state([row("a", 1, "right"), row("a", 0, "right")]) == "ok"
    assert state([row("a", 1, "right"), row("a", 0, "wrong")]) == "alert"
    assert state([row("a", 2, "right"), row("a", 1, "wrong"), row("a", 0, "wrong")]) == "alert"
    assert state([row("a", 2, "right"), row("a", 1, "wrong"), row("a", 0, "right")]) == "ok"


def test_an_expected_abstention_may_improve_but_not_turn_wrong():
    runs = [row("a", 1, "abstained", expected="abstained")]
    assert state([*runs, row("a", 0, "right", expected="abstained")]) == "ok"
    assert state([*runs, row("a", 0, "wrong", expected="abstained")]) == "alert"


def test_a_canary_that_never_passed_does_not_alert():
    assert state([row("a", 1, "wrong"), row("a", 0, "wrong")]) == "ok"


def test_a_model_rung_needs_three_misses_in_a_row():
    def m(days: float, result: str) -> CanaryRow:
        return row("a", days, result, det=False)

    ok = [m(5, "right"), m(4, "right")]
    assert state([*ok, m(2, "right"), m(1, "wrong"), m(0, "wrong")]) == "ok"
    assert state([*ok, m(2, "wrong"), m(1, "wrong"), m(0, "wrong")]) == "alert"
    assert state([*ok, m(2, "wrong"), m(1, "wrong"), m(0, "right")]) == "ok"


def simulate(p_miss: float, days: int, seed: int, regress_from: int | None = None) -> int | None:
    """Three model canaries a day; the first day the check alerts, or None."""
    rng = random.Random(seed)
    rows: list[CanaryRow] = []
    for day in range(days):
        miss = 0.5 if regress_from is not None and day >= regress_from else p_miss
        for case in ("a", "b", "c"):
            result = "wrong" if rng.random() < miss else "right"
            rows.append(row(case, days - 1 - day, result, det=False))
        now = NOW - timedelta(days=days - 1 - day)
        if day and check(rows, provider="rules", now=now).status == "alert":
            return day
    return None


def test_the_model_tolerance_holds_false_alarms_down_and_still_catches_a_drop():
    sims = 400
    # No change, at the dev sweep's Haiku miss rate (3 of 51): a month brings few alarms.
    false = sum(simulate(3 / 51, 30, s) is not None for s in range(sims))
    assert false / sims < 0.05
    # A regression to 50% from day 20 is caught within two weeks in most runs.
    caught = sum(
        (d := simulate(3 / 51, 34, s, regress_from=20)) is not None and d >= 20 for s in range(sims)
    )
    assert caught / sims > 0.85


# --- end to end -----------------------------------------------------------------------


class BrokenRules(RulesEngine):
    """An injected regression: no rule fires on any case, answering or held."""

    async def investigate(self, case, *, events):
        result = await super().investigate(case, events=events)
        return result.model_copy(update={"answer": None, "note": ABSTAINED})


async def test_the_check_alerts_on_an_injected_regression_and_stays_quiet_without(tmp_path):
    for engine, want in ((RulesEngine(), "ok"), (BrokenRules(), "alert")):
        path = tmp_path / f"{want}.jsonl"
        await canary_pass(
            path, RulesEngine(), now=NOW - timedelta(days=1), cases=ROOT / CANARY_CASES
        )
        await canary_pass(path, engine, now=NOW, cases=ROOT / CANARY_CASES)
        report = monitor_report(path, provider="rules", now=NOW)
        canary = next(c for c in report.checks if c.name == "canary")
        assert canary.status == want, canary.detail
    assert "6 canary regressed" in canary.detail  # every rules path, not the abstentions


async def test_a_held_rule_canary_is_met_when_that_rule_fires_and_missed_otherwise(
    tmp_path, monkeypatch
):
    """Every rule set to abstain (as on 2026-12-09; pinned, so a later flip of one rule
    fails nothing here): the rules canary checks which rule fired."""
    from rootcause.application.triage import STATES

    for rule in STATES:
        monkeypatch.setitem(STATES, rule, "abstains")
    path = tmp_path / "l.jsonl"
    await canary_pass(path, RulesEngine(), now=NOW, cases=ROOT / CANARY_CASES)
    rows = {r.case_id: r for r in ledger_io.read_canaries(path)}
    assert all(r.met for r in rows.values())
    held = [p["id"] for p in picks() if p["rule_path"] != "abstain"]
    assert len(held) == 6 and all(rows[c].result == "right" for c in held)

    class WrongRule(RulesEngine):
        async def investigate(self, case, *, events):
            result = await super().investigate(case, events=events)
            note = result.note.replace("rule ", "rule other_", 1)
            return result.model_copy(update={"note": note})

    other = tmp_path / "o.jsonl"
    await canary_pass(other, WrongRule(), now=NOW, cases=ROOT / CANARY_CASES)
    assert all(r.result == "wrong" for r in ledger_io.read_canaries(other) if r.case_id in held)


async def test_canaries_run_once_a_day(tmp_path):
    path = tmp_path / "l.jsonl"
    first = await canary_pass(path, RulesEngine(), now=NOW, cases=ROOT / CANARY_CASES)
    again = await canary_pass(path, RulesEngine(), now=NOW, cases=ROOT / CANARY_CASES)
    assert first.ran == len(picks()) and again.ran == 0
    assert len(ledger_io.read_canaries(path)) == len(picks())


async def test_canary_rows_never_reach_live_numbers(tmp_path):
    path = tmp_path / "l.jsonl"
    ledger_io.append(path, [verdict(1, 3), lab(1)])
    before = monitor_report(path, provider="rules", now=NOW)
    await canary_pass(path, RulesEngine(), now=NOW, cases=ROOT / CANARY_CASES)
    after = monitor_report(path, provider="rules", now=NOW)
    assert before.model_dump(exclude={"checks"}) == after.model_dump(exclude={"checks"})
    assert before.checks[:-1] == after.checks[:-1] and after.checks[-1].name == "canary"
    verdicts, labels = ledger_io.read(path)
    assert len(verdicts) == 1 and len(labels) == 1
    page = dashboard_html([summarize([], provider="rules", now=NOW)], NOW, [],
                          ledger_io.read_canaries(path))  # fmt: skip
    assert "Canaries" in page and "ci-panel-43759376300" in page


async def test_model_canaries_share_the_daily_cap_with_live_triage(tmp_path):
    seen: list[str] = []
    ladder = LadderEngine(
        harness("cheap", answer("infrastructure", []), 0.6, seen),
        harness("strong", answer("infrastructure", []), 0.4, seen),
    )
    path = tmp_path / "l.jsonl"
    done = await canary_pass(path, ladder, now=NOW, daily_cap_usd=1.0, cases=ROOT / CANARY_CASES)
    # Rules-path canaries cost nothing; the model canaries stop when the cap is reached.
    model_runs = [c for c in ledger_io.read_canaries(path) if not c.deterministic]
    assert sum(c.cost_usd for c in model_runs) >= 1.0 and done.skipped
    assert all(c.expected == "right" for c in ledger_io.read_canaries(path))
    live = await monitor_pass(
        "o/r", path, ladder, since="2026-11-01", now=NOW, gh=FakeGh(False, []), daily_cap_usd=1.0
    )
    assert live.triaged == 0 and live.skipped == {"daily spend cap reached": 1}
