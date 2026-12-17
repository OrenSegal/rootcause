"""Each triage rule answers or abstains as `triage.STATES` says (docs/rules-stop-rule-prereg.md).
An abstaining rule never gives an answer, a later rule never answers in its place, and with
every rule answering the engine still reproduces the published `rules` rows."""

import json
from pathlib import Path

import pytest
from test_ladder import MATRIX, ONE_JOB, ci_case, commit, log, spans

from rootcause.adapters.rules import ABSTAINED, RulesEngine
from rootcause.application.triage import ALL_ANSWER, RULES, STATES, State, fired_rule
from rootcause.composition import discover, investigate, load_case, open_events
from rootcause.domain.answers import Outcome
from rootcause.domain.scenario import Case, Category, GroundTruth
from rootcause.domain.store import TelemetryStore

ROOT = Path(__file__).resolve().parent.parent
SWEEP = ROOT / "results" / "sweeps" / "ci-test-2026-11-23"


def case_for(rule: str) -> Case:
    """A case where `rule` is the first rule that fires."""
    jobs, deploys, message = {
        "environment": (ONE_JOB, [commit("c1", "src/a.py")], "Set up: Could not resolve host: x"),
        "docs_only": (ONE_JOB, [commit("c1", "docs/a.rst")], "pytest: exit code 1"),
        "one_commit_named": (ONE_JOB, [commit("c1", "tests/t.py")], "pytest: FAILED tests/t.py::x"),
        "matrix_minority": (MATRIX, [commit("c1", "src/a.py")], "pytest: FAILED tests/n.py::x"),
    }[rule]
    service = "test-3.11" if jobs is MATRIX else "test"
    store = TelemetryStore(logs=[log(1, service, message)], metrics=[], spans=spans(jobs),
                           deploys=deploys)  # fmt: skip
    truth = GroundTruth(category=Category.INFRASTRUCTURE, service="repo",
                        required_evidence_any=["log-0001"], grading="class")  # fmt: skip
    return ci_case(f"ci-{rule}", store, truth)


def test_the_shipped_states_are_the_committed_decision():
    """docs/rules-stop-rule-prereg.md: every rule abstains until the gated loop's evidence flips
    it. Tests that need a fixed state use the `rules_held` / `rules_answer` fixtures, so this is
    the one place a real flip (a reviewed edit through the loop's gate) is meant to show up."""
    assert STATES == dict.fromkeys(STATES, "abstains")


def test_the_fixtures_move_states_only_for_the_test(rules_answer):
    assert set(STATES.values()) == {"answers"}


def test_states_are_restored_after_a_fixture_ran():
    assert STATES == dict.fromkeys(STATES, "abstains")


def test_the_states_name_every_rule_and_follow_the_stop_rule():
    assert set(STATES) == {r.__name__.lstrip("_") for r in RULES}
    # Set to abstain on 2026-12-09 from docs/rule-audit-tables.md; since then only the gated
    # loop's evidence may flip a rule (docs/loop.md), so a flip must not fail this test.
    assert set(STATES.values()) <= {"answers", "abstains"}


@pytest.mark.parametrize("rule", sorted(STATES))
async def test_a_rule_set_to_abstain_never_answers(rule: str):
    answering = await investigate(case_for(rule), RulesEngine(ALL_ANSWER), events=open_events(),
                                  budget_usd=0.0)  # fmt: skip
    assert answering.result.answer is not None
    assert answering.result.answer.summary.startswith(f"rule {rule}:")

    states: dict[str, State] = {**ALL_ANSWER, rule: "abstains"}
    run = await investigate(case_for(rule), RulesEngine(states), events=open_events(),
                            budget_usd=0.0)  # fmt: skip
    assert run.result.outcome is Outcome.NO_ANSWER and run.result.answer is None
    assert not run.grade.passed
    assert fired_rule(run.result.note) == rule and run.result.note != ABSTAINED
    assert all(e in run.result.note for e in answering.result.answer.evidence)  # kept on record


async def test_an_abstaining_rule_does_not_hand_over_to_a_later_rule():
    """environment fires first here, and one_commit_named would also fire."""
    store = TelemetryStore(
        logs=[log(1, "test", "pytest: FAILED tests/t.py::x - Could not resolve host: x")],
        metrics=[], spans=spans(ONE_JOB), deploys=[commit("c1", "tests/t.py")],
    )  # fmt: skip
    truth = GroundTruth(category=Category.INFRASTRUCTURE, service="repo",
                        required_evidence_any=["log-0001"], grading="class")  # fmt: skip
    case = ci_case("ci-both", store, truth)
    states: dict[str, State] = {**ALL_ANSWER, "environment": "abstains"}
    run = await investigate(case, RulesEngine(states), events=open_events(), budget_usd=0.0)
    assert run.result.answer is None and fired_rule(run.result.note) == "environment"


async def test_all_rules_answering_reproduces_the_published_rules_rows():
    published = {
        r["scenario_id"]: (r["grade"]["outcome"], r["grade"]["passed"])
        for r in map(json.loads, (SWEEP / "rows.jsonl").read_text().splitlines())
        if r["config"] == "rules"
    }
    seen = {}
    for path in discover(ROOT / "benchmarks" / "ci" / "test"):
        case = load_case(path)
        run = await investigate(case, RulesEngine(ALL_ANSWER), events=open_events(),
                                budget_usd=0.0)  # fmt: skip
        seen[case.scenario.id] = (run.result.outcome.value, run.grade.passed)
    assert len(seen) == 117 and seen == published


def test_flipping_a_state_moves_the_verdict_stamps_rules_hash(tmp_path, monkeypatch):
    from rootcause import composition
    from rootcause.adapters.heuristic import HeuristicProvider
    from rootcause.application import triage

    before = composition.build_stamp(HeuristicProvider()).rules_hash
    source = Path(triage.__file__).read_text()
    flipped = source.replace('"matrix_minority": "abstains"', '"matrix_minority": "answers"', 1)
    assert flipped != source  # STATES lives in a file the stamp hashes
    copy = tmp_path / "triage.py"
    copy.write_text(flipped)
    monkeypatch.setattr(triage, "__file__", str(copy))
    assert composition.build_stamp(HeuristicProvider()).rules_hash != before
