"""The gated loop (application/loop.py): the rule lifecycle proposes a STATES change from live
evidence, and the gate judges it once on a frozen test part. The ledger fixture is the real
monitor-ledger branch on 2026-12-09."""

import dataclasses
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from test_monitor import NOW, FakeGh

from rootcause.adapters import monitor_ledger as ledger_io
from rootcause.adapters.heuristic import HeuristicProvider
from rootcause.adapters.rules import RulesEngine
from rootcause.application.freeze import FrozenCase, Manifest, case_id, side
from rootcause.application.loop import (
    BAR,
    Proposal,
    RuleLifecycle,
    all_correct_needed,
    flip_states,
    gate,
)
from rootcause.application.monitor import LiveLabel, LiveVerdict, RuleFinding
from rootcause.application.stats import wilson
from rootcause.application.triage import STATES, State
from rootcause.composition import TRIAGE_SOURCE, loop_gate, loop_propose, monitor_pass
from rootcause.domain.scenario import TruthClass

FIXTURE = Path(__file__).parent / "fixtures" / "ledger-2026-12-09.jsonl"
HELD: dict[str, State] = dict.fromkeys(STATES, "abstains")
T0 = datetime(2026, 11, 2, tzinfo=UTC)
FIX = "the fix changed files exactly one tested commit touched"
ENV = "the failed log shows an environment error: 'socket hang up'"
RERUN = "a rerun of the same commit passed"


def _repos(want: str, n: int = 3) -> list[str]:
    found = (f"own{i}/repo{i}" for i in range(10_000))
    return [r for r in found if side(r) == want][:n]


DEV, TEST = _repos("dev"), _repos("test")


def _break(
    i: int,
    repo: str,
    rule: str,
    *,
    right: bool,
    reason: str = FIX,
    model_right: bool | None = None,
    failed: datetime = T0,
) -> tuple[list[LiveVerdict], LiveLabel]:
    """One labelled break where `rule` fired first. A change rule blames commit c<i>; the
    label agrees when `right`. With `model_right`, a ladder verdict from the cheap rung too."""
    change = rule == "one_commit_named"
    guilty = f"{i:040x}"
    truth: TruthClass = "change" if change else "not_change"
    finding = RuleFinding(rule=rule, truth_class=truth, commit=guilty[:10] if change else None)
    if not right:
        finding = finding.model_copy(update={"truth_class": "not_change" if change else "change"})
    rules = LiveVerdict(
        repo=repo, run_id=i, provider="rules", failed_at=failed + timedelta(hours=i),
        triaged_at=failed, outcome="no_answer", finding=finding,
    )  # fmt: skip
    verdicts = [rules]
    if model_right is not None:
        model_truth = truth if model_right else ("not_change" if change else "change")
        verdicts.append(
            rules.model_copy(update={
                "provider": "ladder:claude-haiku-5-5>claude-opus-5-5", "outcome": "answered",
                "truth_class": model_truth, "rung": "cheap",
                "commit": guilty[:10] if model_truth == "change" else None,
            })
        )  # fmt: skip
    label = LiveLabel(
        repo=repo, run_id=i, labelled_at=failed + timedelta(days=3), truth_class=truth,
        commit=guilty if change else None, reason=reason,
    )  # fmt: skip
    return verdicts, label


def _ledger(*breaks: tuple[list[LiveVerdict], LiveLabel]):
    return [v for vs, _ in breaks for v in vs], [lab for _, lab in breaks]


def _many(n, repos, rule, **kw):
    return [_break(i, repos[i % len(repos)], rule, **kw) for i in range(n)]


# --- Rule lifecycle --------------------------------------------------------------------------


def test_todays_ledger_proposes_no_change_for_insufficient_n():
    verdicts, labels = ledger_io.read(FIXTURE)
    proposal = RuleLifecycle(STATES).propose(verdicts, labels)
    assert proposal.changes == {}
    assert proposal.summary.startswith("No change: insufficient n")
    assert all(e.n == 0 for e in proposal.evidence)


def test_the_bar_takes_73_right_of_73():
    assert all_correct_needed() == 73
    assert wilson(73, 73)[0] >= BAR > wilson(72, 72)[0]


def test_a_held_rule_is_promoted_only_at_the_bar():
    short = _ledger(*_many(72, DEV, "one_commit_named", right=True))
    assert RuleLifecycle(HELD).propose(*short).changes == {}
    enough = _ledger(*_many(73, DEV, "one_commit_named", right=True))
    proposal = RuleLifecycle(HELD).propose(*enough)
    assert proposal.changes == {"one_commit_named": "answers"}
    one_wrong = _ledger(*_many(72, DEV, "one_commit_named", right=True),
                        _break(999, DEV[0], "one_commit_named", right=False))  # fmt: skip
    assert RuleLifecycle(HELD).propose(*one_wrong).changes == {}


def test_an_answering_rule_is_demoted_below_the_bar():
    states: dict[str, State] = {**HELD, "matrix_minority": "answers"}
    breaks = _many(25, DEV, "matrix_minority", right=True)
    breaks += [_break(100 + i, DEV[0], "matrix_minority", right=False) for i in range(5)]
    proposal = RuleLifecycle(states).propose(*_ledger(*breaks))
    assert proposal.changes == {"matrix_minority": "abstains"}
    e = next(e for e in proposal.evidence if e.rule == "matrix_minority")
    assert (e.n, e.correct) == (30, 25)


def test_environment_labels_are_not_evidence_for_the_environment_rule():
    circular = _ledger(*_many(80, DEV, "environment", right=True, reason=ENV))
    proposal = RuleLifecycle(HELD).propose(*circular)
    e = next(e for e in proposal.evidence if e.rule == "environment")
    assert (e.n, e.excluded, proposal.changes) == (0, 80, {})
    # The same labels count for another rule, and re-run labels count for this one.
    other = _ledger(*_many(80, DEV, "matrix_minority", right=True, reason=ENV))
    assert RuleLifecycle(HELD).propose(*other).changes == {"matrix_minority": "answers"}
    rerun = _ledger(*_many(80, DEV, "environment", right=True, reason=RERUN))
    assert RuleLifecycle(HELD).propose(*rerun).changes == {"environment": "answers"}


def test_test_side_repositories_and_breaks_after_the_cutoff_are_not_evidence():
    on_test = _ledger(*_many(80, TEST, "one_commit_named", right=True))
    assert RuleLifecycle(HELD).propose(*on_test).changes == {}
    late = _ledger(*_many(80, DEV, "one_commit_named", right=True))
    cut = RuleLifecycle(HELD, cutoff=T0).propose(*late)
    assert cut.changes == {} and cut.cutoff == T0


def test_a_flip_edits_one_states_line_of_triage_py():
    source = TRIAGE_SOURCE.read_text()
    now = STATES["docs_only"]
    to: State = "answers" if now == "abstains" else "abstains"
    flipped = flip_states(source, {"docs_only": to})
    changed = [
        (a, b) for a, b in zip(source.splitlines(), flipped.splitlines(), strict=True) if a != b
    ]
    assert changed == [(f'    "docs_only": "{now}",', f'    "docs_only": "{to}",')]
    with pytest.raises(ValueError, match="no single line"):
        flip_states(source, {"no_such_rule": "answers"})


async def test_the_monitor_records_the_first_rules_finding_on_every_verdict(tmp_path, monkeypatch):
    """Held or answering, for the rules and for a model provider alike."""
    monkeypatch.setitem(STATES, "one_commit_named", "abstains")
    path = tmp_path / "ledger.jsonl"
    gh = FakeGh(False, [])
    named = "\t".join(["test (macos-latest)", "install + doctor", "2026-10-02T06:14:40Z"])
    gh.raw = dataclasses.replace(
        gh.raw, failed_log=gh.raw.failed_log + f"{named} FAILED mods/handoff/hooks/register.ts\n"
    )
    for engine in (RulesEngine(), HeuristicProvider()):
        await monitor_pass("o/r", path, engine, since="2026-11-01", now=NOW, gh=gh)
    verdicts, _ = ledger_io.read(path)
    assert [v.provider for v in verdicts] == ["rules", "heuristic"]
    expected = RuleFinding(rule="one_commit_named", truth_class="change", commit="7dbc2abc9e")
    assert all(v.finding == expected for v in verdicts)
    assert verdicts[0].truth_class is None  # the rule is held: no answer, finding kept


# --- Gate ------------------------------------------------------------------------------------


def _frozen(breaks) -> list[FrozenCase]:
    out = []
    for vs, lab in breaks:
        v = vs[0]
        out.append(
            FrozenCase(
                id=case_id(v.repo, v.run_id), repo=v.repo, run_id=v.run_id, run_url="",
                side=side(v.repo), failed_at=v.failed_at, labelled_at=lab.labelled_at,
                truth_class=lab.truth_class, commit=lab.commit, reason=lab.reason,
                label_source="fix", stamps={},
            )
        )  # fmt: skip
    return out


def _promote(rule: str) -> Proposal:
    cutoff = datetime(2026, 12, 1, tzinfo=UTC)
    return Proposal(
        kind="states",
        changes={rule: "answers"},
        evidence=[],
        cutoff=cutoff,
        sides=["dev"],
        summary="",
    )


def _gate(breaks, proposal, log=()):
    verdicts = [v for vs, _ in breaks for v in vs]
    return gate(_frozen(breaks), verdicts, set_month="2026-12", baseline=HELD,
                proposal=proposal, log=list(log), now=NOW)  # fmt: skip


def test_a_precise_rule_over_a_wrong_model_reads_better():
    breaks = _many(20, TEST, "one_commit_named", right=True, model_right=False)
    reading = _gate(breaks, _promote("one_commit_named"))
    assert reading.outcome == "better" and reading.usable == 20


def test_an_imprecise_rule_over_a_right_model_reads_regression():
    breaks = _many(20, TEST, "matrix_minority", right=False, model_right=True)
    assert _gate(breaks, _promote("matrix_minority")).outcome == "regression"


def test_demoting_an_imprecise_rule_over_a_right_model_reads_better():
    """Cases triaged while the rule was held carry a model answer, so a demotion can be read."""
    breaks = _many(20, TEST, "matrix_minority", right=False, model_right=True)
    verdicts = [v for vs, _ in breaks for v in vs]
    demote = _promote("matrix_minority").model_copy(
        update={"changes": {"matrix_minority": "abstains"}}
    )
    answering: dict[str, State] = {**HELD, "matrix_minority": "answers"}
    reading = gate(
        _frozen(breaks), verdicts, set_month="2026-12", baseline=answering, proposal=demote,
        log=[], now=NOW,
    )  # fmt: skip
    assert reading.outcome == "better"


def test_too_few_cases_or_no_model_answer_reads_insufficient_with_the_n_it_needs():
    few = _many(3, TEST, "one_commit_named", right=True, model_right=False)
    reading = _gate(few, _promote("one_commit_named"))
    assert reading.outcome == "insufficient"
    assert reading.needed == "3 cases differ, all one way; the sign test needs at least 6."
    rules_only = _many(20, TEST, "one_commit_named", right=True)  # no ladder verdicts
    reading = _gate(rules_only, _promote("one_commit_named"))
    assert reading.outcome == "insufficient" and reading.usable == 0
    assert reading.unusable == {"no ladder verdict recorded": 20}
    # Dev-side cases are never read by the gate.
    on_dev = _many(20, DEV, "one_commit_named", right=True, model_right=False)
    assert _gate(on_dev, _promote("one_commit_named")).cases == 0


def test_a_test_part_is_read_once_per_kind_and_never_after_it_informed_the_change():
    breaks = _many(20, TEST, "one_commit_named", right=True, model_right=False)
    first = _gate(breaks, _promote("one_commit_named"))
    with pytest.raises(ValueError, match="already read"):
        _gate(breaks, _promote("docs_only"), log=[first])
    late = _promote("one_commit_named").model_copy(
        update={"cutoff": datetime(2026, 12, 15, tzinfo=UTC)}
    )
    with pytest.raises(ValueError, match="not all before"):
        _gate(breaks, late)
    with pytest.raises(ValueError, match="not all before"):
        _gate(breaks, _promote("one_commit_named").model_copy(update={"cutoff": None}))


def test_with_no_frozen_set_the_gate_reads_nothing(tmp_path: Path):
    proposal = loop_propose(FIXTURE, sets=tmp_path / "none")
    assert proposal.cutoff is None
    log = tmp_path / "gate-log.jsonl"
    assert loop_gate(FIXTURE, proposal, log, now=NOW, sets=tmp_path / "none") is None
    assert not log.exists()


def test_the_gate_log_records_every_look(tmp_path: Path, monkeypatch):
    monkeypatch.setitem(STATES, "one_commit_named", "abstains")  # the baseline being promoted
    breaks = _many(20, TEST, "one_commit_named", right=True, model_right=False)
    ledger = tmp_path / "ledger.jsonl"
    ledger_io.append(ledger, [v for vs, _ in breaks for v in vs])
    sets = tmp_path / "live"
    (sets / "2026-12").mkdir(parents=True)
    manifest = Manifest(month="2026-12", cutoff=NOW, seed="s", dev_share=0.5, ledger_sha256="",
                        cases=_frozen(breaks), unreadable=[])  # fmt: skip
    (sets / "2026-12" / "manifest.json").write_text(manifest.model_dump_json())
    log = tmp_path / "gate-log.jsonl"
    proposal = _promote("one_commit_named")
    reading = loop_gate(ledger, proposal, log, now=NOW, sets=sets)
    assert reading is not None and reading.outcome == "better"
    assert len(log.read_text().splitlines()) == 1
    with pytest.raises(ValueError, match="already read"):
        loop_gate(ledger, proposal, log, now=NOW, sets=sets)
