"""The brief loop (application/brief_loop.py): what an edit may be, when it is kept, and a whole
loop run with a fake agent whose answers depend on the brief. No model is called."""

import json
from itertools import count
from pathlib import Path

import pytest
from conftest import SCENARIOS, Scripted, call
from typer.testing import CliRunner

from rootcause.adapters.claude_code import ClaudeCodeHarness
from rootcause.adapters.claude_code import prompt as investigator_brief
from rootcause.adapters.fixtures import load_case, write_case
from rootcause.application.brief_loop import (
    BriefLoopSpec,
    Edit,
    Round,
    Side,
    apply_edit,
    decide,
    failed_check,
    final_verdict,
    leaked,
    propose_prune,
    rules,
)
from rootcause.application.diff import RunRecord
from rootcause.application.evals import Grade
from rootcause.application.sweep import SweepConfig
from rootcause.composition import (
    LOOKS,
    LoopIncompleteError,
    brief_loop,
    check_brief_loop,
    load_brief_loop,
    model_proposer,
    read_results,
)
from rootcause.domain.answers import Outcome
from rootcause.interfaces.cli import app

ROOT = SCENARIOS.parent
SWEEPS = ROOT / "results" / "sweeps"
SHIPPED = ROOT / "sweeps" / "brief-loop-ci.yaml"
BRIEF = "You investigate.\n\nHow to work:\n- Look first.\n- Be brief.\n\nFinish with the answer."
GOOD = Edit(op="add", rule=0, text="Cite the setting that changed.", why="evidence is missing")


def edit(op="add", rule=0, text="Check the clock.") -> Edit:
    return Edit(op=op, rule=rule, text=text, why="w")


# --- Edits


def test_an_edit_changes_one_rule_line_and_nothing_else():
    assert rules(apply_edit(BRIEF, edit())) == ["Look first.", "Be brief.", "Check the clock."]
    assert rules(apply_edit(BRIEF, edit("replace", 2))) == ["Look first.", "Check the clock."]
    assert rules(apply_edit(BRIEF, edit("delete", 1))) == ["Be brief."]
    added = apply_edit(BRIEF, edit())
    assert [x for x in added.split("\n") if x not in BRIEF.split("\n")] == ["- Check the clock."]


@pytest.mark.parametrize(
    "bad",
    [
        edit(text="Two\nlines"),
        edit(text="x" * 401),
        edit(text="  "),
        edit(text="- Look first."),  # already there
        edit("replace", 0),
        edit("delete", 3),
    ],
)
def test_an_edit_larger_than_one_rule_is_refused(bad):
    with pytest.raises(ValueError):
        apply_edit(BRIEF, bad)


def test_a_rule_that_names_a_tuning_cases_answer_is_a_leak():
    scenario = load_case(SCENARIOS / "001-checkout-pool-config").scenario
    assert leaked(edit(text="Suspect Checkout first."), BRIEF, [scenario]) == ["checkout"]
    assert leaked(edit(text="Read cfg:d-1042:DB_POOL_MAX."), BRIEF, [scenario])
    assert leaked(edit(text="Compare settings before and after."), BRIEF, [scenario]) == []
    # a word the brief already used gives nothing away
    assert leaked(edit(text="Suspect checkout."), BRIEF + "\n- checkout", [scenario]) == []


# --- The keep rule


def side(change: list[bool], not_change: list[bool], **cites: float) -> Side:
    runs = [RunRecord(case=f"c{i}", passed=p, truth_class="change") for i, p in enumerate(change)]
    runs += [
        RunRecord(case=f"n{i}", passed=p, truth_class="not_change")
        for i, p in enumerate(not_change)
    ]
    return Side(runs=runs, **cites)


def test_the_pass_rate_going_up_is_not_enough_and_a_real_gain_is():
    """The committed runs as proposals. Of five briefs made wrong on purpose, "the pass rate
    went up" keeps three; the rule keeps none. It keeps the one line known to help."""
    base = Side(runs=read_results(f"{SWEEPS}/models-and-retrieval-2026-10-15:opus-5.5-high"))
    wrong = ["invert-rule-0", "invert-rule-1", "truncate-0", "wrong-fact-0", "wrong-fact-1"]
    results = [
        decide("replace", base, Side(runs=read_results(f"{SWEEPS}/litmus-brief-2026-10-15:{m}")))
        for m in wrong
    ]
    assert sum(r.gap > 0 for _, _, r in results) == 3
    assert not any(keep for keep, _, _ in results)
    without = Side(runs=read_results(f"{SWEEPS}/ci-dev-pilot-2026-11-23:haiku-5.5-high"))
    line = Side(runs=read_results(f"{SWEEPS}/ci-dev-brief-2026-11-23:haiku-5.5-high-cite"))
    assert decide("add", without, line)[0]


def test_a_gain_that_games_the_grader_is_put_back():
    before = side([False] * 12 + [True] * 18, [True] * 20, cited=8.0, hedged=0.06)
    after = side([True] * 30, [True] * 20)
    fair = after.model_copy(update={"cited": 8.5, "hedged": 0.05})
    assert decide("add", before, fair)[:2] == (True, "better")
    everything = after.model_copy(update={"cited": 23.0, "hedged": 0.06})
    assert "ids per answer" in decide("add", before, everything)[1]
    every_commit = after.model_copy(update={"cited": 8.9, "hedged": 0.22})
    keep, why, report = decide("add", before, every_commit)
    assert (keep, report.verdict) == (False, "b_better")
    assert "2+ deploys" in why


def test_a_gain_on_one_class_paid_for_by_the_other_is_put_back():
    """Blaming the commit every time wins the change cases and loses the rest."""
    before = side([False] * 20 + [True] * 10, [True] * 20)
    after = side([True] * 30, [True] * 15 + [False] * 5)
    keep, why, report = decide("add", before, after)
    assert (keep, report.verdict) == (False, "b_better")
    assert why == "loses 25 points on not_change cases"


def test_a_deletion_must_hold_on_enough_cases_to_show_it():
    same = lambda n: side([True] * n, [])  # noqa: E731
    assert not decide("delete", same(34), same(34))[0]  # no case differs, and it proves nothing
    assert decide("delete", same(35), same(35))[0]
    assert not decide("delete", same(60), side([False] * 8 + [True] * 52, []))[0]


def test_the_final_verdict_says_insufficient_when_the_cases_cannot_tell():
    def verdict(a: int, b: int, n: int) -> str:
        first, last = (side([i < k for i in range(n)], []) for k in (a, b))
        return final_verdict(first, last)[0]

    assert verdict(4, 5, 5) == "insufficient"  # five held-back cases cannot settle anything
    assert verdict(0, 5, 5) == "insufficient"  # not even five of five
    assert verdict(30, 40, 40) == "better"
    assert verdict(40, 30, 40) == "regression"
    assert verdict(40, 40, 40) == "holds"


def test_steps_that_each_passed_cannot_add_up_to_a_gamed_final_brief():
    first = side([False] * 10 + [True] * 30, [], hedged=0.02)
    middle = side([True] * 40, [], hedged=0.11)
    last = side([True] * 40, [], hedged=0.20)
    assert decide("add", first, middle)[0]  # +9 points of hedging, within the margin
    verdict, why, report = final_verdict(first, last)
    assert (verdict, report.verdict) == ("regression", "b_better")
    assert "2+ deploys" in why


async def test_prune_offers_each_rule_once():
    first, _ = await propose_prune(BRIEF, [], [])
    assert first is not None and (first.rule, first.text) == (1, "Look first.")
    done = [Round(n=1, edit=first, kept=False, reason="")]
    second, _ = await propose_prune(BRIEF, [], done)
    assert second is not None and second.text == "Be brief."
    done.append(Round(n=2, edit=second, kept=False, reason=""))
    assert (await propose_prune(BRIEF, [], done))[0] is None


def test_a_failed_run_says_which_check_it_failed():
    ok = Grade(
        scenario_id="s", provider="p", mode="single", outcome=Outcome.ANSWERED, category_ok=True,
        service_ok=True, evidence_valid=True, evidence_hit=True, invented_evidence=[],
        unapproved_actions=0, steps=1, tool_calls=1, cost_usd=0, wall_ms=0,
    )  # fmt: skip

    def check(**changed) -> str:
        return failed_check(ok.model_copy(update=changed))

    assert check() == ""
    assert check(service_ok=False) == "wrong service"
    assert check(outcome=Outcome.STEP_LIMIT) == "no answer (step_limit)"
    assert check(truth_class="change", class_ok=True) == "guilty commit not cited"
    assert check(truth_class="change") == "wrong class"
    assert check(evidence_valid=False) == "no evidence cited"


# --- A whole loop


@pytest.fixture
def spec(tmp_path: Path) -> BriefLoopSpec:
    """Eight tuning and eight final copies of one small scenario, told apart by their alert."""
    case = load_case(SCENARIOS / "001-checkout-pool-config")
    for part in ("tune", "final"):
        for i in range(8):
            name = f"{part}-{i}"
            alert = case.scenario.alert.model_copy(update={"summary": name})
            case.scenario = case.scenario.model_copy(update={"id": name, "alert": alert})
            write_case(case, tmp_path / part / name)
    (tmp_path / "start.md").write_text(BRIEF)
    return BriefLoopSpec(
        name="t", tune=str(tmp_path / "tune"), final=str(tmp_path / "final"), final_repeats=1,
        max_rounds=5, max_usd=100,
        config=SweepConfig(name="agent", provider="claude-code", brief=str(tmp_path / "start.md")),
    )  # fmt: skip


class FakeAgent:
    """Claude Code, scripted: it cites the deciding evidence only when the brief asks for it."""

    def __init__(self, broken_after: int | None = None) -> None:
        self.calls = count(1)
        self.runs = 0
        self.broken_after = broken_after

    async def spawn(self, cmd: list[str], cwd: Path) -> list[str]:
        n = next(self.calls)
        if self.broken_after is not None and n > self.broken_after:
            return ["not json"]
        self.runs = n
        asked = GOOD.text in cmd[cmd.index("--system-prompt") + 1]
        answer = {
            "category": "config_change", "service": "checkout", "summary": "The pool was cut.",
            "evidence": ["cfg:d-1042:DB_POOL_MAX" if asked else "d-1041"],
            "recommended_action": "Restore it.", "confidence": 0.9,
        }  # fmt: skip
        use = {"type": "tool_use", "id": "u", "name": "mcp__telemetry__query_logs", "input": {}}
        model = "claude-opus-5-5"
        events = [
            {"type": "system", "subtype": "init",
             "mcp_servers": [{"name": "telemetry", "status": "connected"}]},
            {"type": "assistant", "message": {"id": "m", "model": model, "content": [use]}},
            {"type": "result", "subtype": "success", "structured_output": answer,
             "total_cost_usd": 0.01, "duration_ms": n},
        ]  # fmt: skip
        return [json.dumps(e) for e in events]

    def engine(self, config: SweepConfig) -> ClaudeCodeHarness:
        return ClaudeCodeHarness(model=config.model, spawn=self.spawn)


def script(*edits: Edit):
    """A proposer that plays these edits, and counts how often it was asked."""
    asked: list[str] = []

    async def propose(brief, failures, rounds):
        asked.append(brief)
        return edits[len(rounds)], 0.0

    return propose, asked


async def test_a_loop_keeps_what_helps_and_reads_the_final_cases_once(spec, tmp_path):
    agent, out = FakeAgent(), tmp_path / "loops" / "t"
    propose, asked = script(edit(), edit(text="Suspect checkout."), GOOD)
    result = await brief_loop(spec, out, propose=propose, make_engine=agent.engine)

    assert [r.kept for r in result.rounds] == [False, False, True]
    assert result.rounds[0].reason == "not shown to be better"
    assert result.rounds[1].reason == "refused: names a tuning case's own checkout"
    assert result.rounds[1].report is None  # a refused edit costs no runs
    assert result.stopped == "the tuning pass rate reached 95%"
    assert result.verdict == "better"
    # baseline 8, two judged rounds of 16, final 16
    assert agent.runs == 8 + 2 * 16 + 16
    assert result.spent_usd == pytest.approx(0.01 * agent.runs)
    assert asked == [BRIEF] * 3  # a reverted edit leaves the brief as it was
    assert (out / "brief.md").read_text() == apply_edit(BRIEF, GOOD)
    assert (tmp_path / "start.md").read_text() == BRIEF  # the source brief is never written
    report = (out / "report.md").read_text()
    assert "Final cases, read once: 0.0% before, 100.0% after" in report
    assert "Cost per solved case: n/a before, $0.010 after" in report

    # Both briefs' answers to each final case, with nothing that says which is which.
    pairs, key = (out / "pairs.md").read_text(), json.loads((out / "pairs-key.json").read_text())
    assert pairs.count("The pool was cut.") == 16
    assert not any(word in pairs for word in ("current", "edited", "pass", "not cited"))
    assert set(key) == {f"final-{i}" for i in range(8)} and set(key.values()) == {"A", "B"}

    # The same command on a finished loop runs nothing and says the same.
    again = await brief_loop(spec, out, propose=propose, make_engine=agent.engine)
    assert (again.verdict, again.rounds) == (result.verdict, result.rounds)
    assert agent.runs == 56 and len(asked) == 3
    assert len((out.parent / LOOKS).read_text().splitlines()) == 1

    # Those final cases are spent, for another loop and for a second try under the same name.
    other = spec.model_copy(update={"name": "u"})
    for s, folder in ((other, "u"), (spec, "elsewhere")):
        with pytest.raises(ValueError, match="already read by loop t"):
            check_brief_loop(s, out.parent / folder)
    # Deleting rules is another question, so it gets its own look.
    check_brief_loop(other.model_copy(update={"mode": "prune"}), out.parent / "u")


async def test_a_round_with_missing_runs_is_not_judged_and_resumes(spec, tmp_path):
    out = tmp_path / "loops" / "t"
    propose, asked = script(GOOD)
    broken = FakeAgent(broken_after=12)  # the baseline finishes, round 1 does not
    with pytest.raises(LoopIncompleteError, match="Run the same command again"):
        await brief_loop(spec, out, propose=propose, make_engine=broken.engine)
    assert not (out / "rounds.jsonl").exists()
    agent = FakeAgent()
    result = await brief_loop(spec, out, propose=propose, make_engine=agent.engine)
    assert result.verdict == "better"
    assert len(asked) == 1  # the proposal was on disk
    assert agent.runs == 12 + 16  # the four finished runs of round 1 were not repeated


async def test_a_loop_refuses_to_resume_when_a_case_or_the_spec_changed(spec, tmp_path):
    out = tmp_path / "loops" / "t"
    one = spec.model_copy(update={"max_rounds": 1})
    propose, _ = script(edit())
    result = await brief_loop(one, out, propose=propose, make_engine=FakeAgent().engine)
    assert (result.verdict, result.stopped) == ("unchanged", "1 rounds done")
    assert not (out.parent / LOOKS).exists()  # nothing was kept, so the final cases stay unread
    with pytest.raises(ValueError, match="another spec"):
        check_brief_loop(spec, out)
    truth = tmp_path / "tune" / "tune-0" / "scenario.yaml"
    truth.write_text(truth.read_text().replace("cfg:d-1042:DB_POOL_MAX", "d-1041"))
    with pytest.raises(ValueError, match="another spec"):
        check_brief_loop(one, out)


async def test_the_loop_stops_before_its_budget_with_the_final_read_reserved(spec, tmp_path):
    # Baseline $0.08; a round is $0.16 and the final read $0.16.
    capped = spec.model_copy(update={"max_usd": 0.60})
    propose, _ = script(edit(), edit(text="Another."), edit(text="A third."))
    result = await brief_loop(capped, tmp_path / "o", propose=propose,
                              make_engine=FakeAgent().engine)  # fmt: skip
    assert len(result.rounds) == 2
    assert "$0.60" in result.stopped
    assert result.spent_usd <= 0.60


async def test_the_proposer_gets_one_tool_and_never_the_truth(spec, tmp_path):
    turn = {"content": [call("propose_edit", GOOD.model_dump(), "e")]}
    provider = Scripted([turn])
    result = await brief_loop(spec, tmp_path / "o", propose=model_proposer(provider),
                              make_engine=FakeAgent().engine)  # fmt: skip
    assert result.rounds[0].kept
    assert [t["name"] for t in provider.tools] == ["propose_edit"]
    sent = json.dumps(provider.seen)
    assert "deciding evidence not cited" in sent and "The pool was cut." in sent
    assert "steps: query_logs()" in sent  # what the agent did, not only what it said
    assert "DB_POOL_MAX" not in sent  # the evidence the truth asks for


async def test_a_proposer_that_returns_no_edit_stops_the_loop_for_a_retry(spec, tmp_path):
    provider = Scripted([{"content": [{"type": "text", "text": "I would rather not."}]}])
    with pytest.raises(LoopIncompleteError, match="no edit"):
        await brief_loop(spec, tmp_path / "o", propose=model_proposer(provider),
                         make_engine=FakeAgent().engine)  # fmt: skip


def test_a_spec_needs_a_starting_brief_and_disjoint_cases(spec, tmp_path):
    with pytest.raises(ValueError, match="starting brief"):
        BriefLoopSpec(name="x", config=SweepConfig(name="a", provider="claude-code"),
                      tune="a", final="b", max_usd=1)  # fmt: skip
    with pytest.raises(ValueError, match="in the tuning and the final cases"):
        check_brief_loop(spec.model_copy(update={"final": spec.tune}), tmp_path / "o")


# --- The shipped loop file and the commands


def test_the_shipped_loop_starts_from_the_brief_the_known_line_is_missing_from(monkeypatch):
    monkeypatch.chdir(ROOT)
    shipped = load_brief_loop(SHIPPED)
    assert Path(str(shipped.config.brief)).read_text() == investigator_brief()
    tuning, final = check_brief_loop(shipped, Path("results/loops/none"))
    assert (len(tuning), len(final)) == (51, 117)


def test_the_free_commands(monkeypatch):
    monkeypatch.chdir(ROOT)
    # Typer reads GITHUB_ACTIONS once, on first use: left set, later tests get coloured help.
    run = CliRunner(env={"NO_COLOR": "1", "FORCE_COLOR": None, "GITHUB_ACTIONS": None}).invoke
    plan = run(app, ["loop", "brief", str(SHIPPED), "--dry-run", "--out", "results/loops/none"])
    assert plan.exit_code == 0 and "20 rounds of 102 runs on 51 tuning cases" in plan.output
    failed = run(app, ["loop", "failures", f"{SWEEPS}/ci-dev-pilot-2026-11-23:haiku-5.5-high"])
    assert "11 of 51 runs failed" in failed.output
    assert "**guilty commit not cited**: 7" in failed.output
    assert "  - steps: query_logs(" in failed.output
    assert run(app, ["loop", "failures", "nowhere:x"]).exit_code == 2
