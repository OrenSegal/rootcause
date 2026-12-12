"""Monthly frozen sets (application/freeze.py): which labelled breaks go in, how they split,
and that a committed set never changes."""

import inspect
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from test_monitor import NOW, SHA, FakeGh

from rootcause.adapters import github_actions
from rootcause.adapters.heuristic import HeuristicProvider
from rootcause.application.freeze import label_source, pick, side
from rootcause.application.monitor import LiveLabel, LiveVerdict
from rootcause.composition import (
    LIVE_SETS,
    freeze_month,
    investigate,
    load_case,
    monitor_pass,
    open_events,
    verify_frozen,
)
from rootcause.domain.scenario import TruthClass

# Every reason a class label can carry (adapters/github_actions.label).
REASONS = {
    "a rerun of the same commit passed": "rerun",
    "a tested workflow edit caused 'x'; the fix edits it": "environment",
    "the failed log shows an environment error: 'socket hang up'": "environment",
    "the fix only changed pins no tested commit touched": "fix",
    "the fix only changed config one tested commit touched": "fix",
    "the fix changed files exactly one tested commit touched": "fix",
}


@pytest.mark.parametrize(("reason", "source"), sorted(REASONS.items()))
def test_each_label_reason_has_one_source(reason: str, source: str):
    assert label_source(reason) == source


def test_the_reasons_above_are_all_the_labeller_gives():
    """A new labelling rule must say whether it is independent of the triage rules."""
    body = inspect.getsource(github_actions.label)
    assert len(re.findall(r"\bLabel\(", body)) == len(REASONS)


def test_a_repository_stays_on_one_side_and_the_split_is_near_half():
    repos = [f"owner{i}/repo{i}" for i in range(2000)]
    sides = [side(r) for r in repos]
    assert sides == [side(r) for r in repos]
    assert side("Pydantic/Pydantic") == side("pydantic/pydantic")
    assert 0.45 < sides.count("dev") / len(sides) < 0.55


# The sides docs/live-sets.md published for the D2 panel. Growing the watched list must
# never move one of them: a test repository seen on dev would spoil every later test part.
D2_SIDES = {
    "OrenSegal/rootcause": "test", "pytest-dev/pytest-asyncio": "test", "urllib3/urllib3": "test",
    "scrapy/scrapy": "test", "holoviz/panel": "test", "aio-libs/yarl": "dev",
    "networkx/networkx": "dev", "pydantic/pydantic": "dev",
}  # fmt: skip
REPOS_FILE = Path(__file__).parents[1] / "docs" / "monitor-repos.txt"


def test_the_watched_list_keeps_every_published_side():
    listed = [x for x in REPOS_FILE.read_text().splitlines() if x and not x.startswith("#")]
    assert all(re.fullmatch(r"[\w.-]+/[\w.-]+", r) for r in listed)
    assert len({r.lower() for r in listed}) == len(listed)
    assert set(D2_SIDES) - {"OrenSegal/rootcause"} <= set(listed)
    assert {r: side(r) for r in D2_SIDES} == D2_SIDES


def _verdict(run_id: int, failed: datetime, provider: str = "rules") -> LiveVerdict:
    return LiveVerdict(
        repo="o/r", run_id=run_id, provider=provider, failed_at=failed, triaged_at=failed,
        outcome="no_answer",
    )  # fmt: skip


def _label(run_id: int, at: datetime, truth: TruthClass | None = "not_change") -> LiveLabel:
    return LiveLabel(
        repo="o/r", run_id=run_id, labelled_at=at, truth_class=truth,
        reason="a rerun of the same commit passed" if truth else "dropped",
    )  # fmt: skip


def test_pick_keeps_the_months_labelled_breaks_at_the_cutoff():
    nov, dec = datetime(2026, 11, 10, tzinfo=UTC), datetime(2026, 12, 3, tzinfo=UTC)
    cutoff = datetime(2026, 12, 8, tzinfo=UTC)
    verdicts = [_verdict(i, nov) for i in (1, 2, 3, 4, 5)] + [_verdict(6, dec)]
    labels = [
        _label(1, nov),  # in
        _label(2, nov, None),  # dropped by the labeller
        _label(3, cutoff + timedelta(hours=1)),  # labelled after the cut-off
        _label(4, nov), _label(4, dec, None),  # a later drop replaces the label
        _label(5, nov),  # excluded (benchmark case or an earlier set)
        _label(6, dec),  # another month
    ]  # fmt: skip
    got = pick(verdicts, labels, month="2026-11", cutoff=cutoff, exclude={("o/r", 5)})
    assert [c.run_id for c in got] == [1]
    assert got[0].label_source == "rerun" and got[0].stamps == {"rules": None}


async def _ledger_with_one_labelled_break(tmp_path: Path) -> Path:
    path = tmp_path / "ledger.jsonl"
    engine = HeuristicProvider()
    await monitor_pass("o/r", path, engine, since="2026-11-01", now=NOW, gh=FakeGh(False, []))
    gh = FakeGh(True, ["mods/handoff/hooks/register.ts"])
    await monitor_pass("o/r", path, engine, since="2026-11-01", now=NOW, gh=gh)
    return path


async def test_a_frozen_set_is_a_benchmark_set_and_never_changes(tmp_path: Path):
    ledger = await _ledger_with_one_labelled_break(tmp_path)
    out = tmp_path / "live"
    gh = FakeGh(True, ["mods/handoff/hooks/register.ts"])
    manifest = freeze_month(ledger, "2026-11", cutoff=NOW, out=out, gh=gh, exclude=frozenset())
    assert manifest is not None and len(manifest.cases) == 1
    c = manifest.cases[0]
    assert (c.truth_class, c.commit, c.label_source) == ("change", SHA, "fix")
    case_dir = out / "2026-11" / c.side / c.id
    assert sorted(p.name for p in case_dir.iterdir()) == [
        "deploys.json", "logs.jsonl.gz", "metrics.json", "scenario.yaml", "traces.json"
    ]  # fmt: skip
    assert (out / "2026-11" / "provenance" / c.id / "run.json.gz").exists()
    # The case loads and grades by class, like a benchmark case.
    case = load_case(case_dir)
    assert case.scenario.truth and case.scenario.truth.grading == "class"
    assert case.scenario.truth.required_evidence_any == [SHA[:10]]
    run = await investigate(case, HeuristicProvider(), events=open_events(), budget_usd=0.0)
    assert run.grade.truth_class == "change"
    assert verify_frozen(out) == []
    # Immutable: a second freeze of the month refuses, and any edit is caught.
    with pytest.raises(ValueError, match="never changes"):
        freeze_month(ledger, "2026-11", cutoff=NOW, out=out, gh=gh, exclude=frozenset())
    (case_dir / "metrics.json").write_text("[]\n ")
    assert verify_frozen(out) == [f"2026-11/{c.side}/{c.id}/metrics.json: changed"]
    (case_dir / "extra.txt").write_text("x")
    assert f"2026-11/{c.side}/{c.id}/extra.txt: added or removed" in verify_frozen(out)


async def test_an_empty_month_writes_nothing(tmp_path: Path):
    ledger = await _ledger_with_one_labelled_break(tmp_path)
    out = tmp_path / "live"
    gh = FakeGh(True, [])
    assert freeze_month(ledger, "2026-10", cutoff=NOW, out=out, gh=gh) is None
    assert not out.exists()


async def test_benchmark_and_frozen_cases_are_never_frozen_again(tmp_path: Path):
    ledger = await _ledger_with_one_labelled_break(tmp_path)
    gh = FakeGh(True, ["mods/handoff/hooks/register.ts"])
    skip = frozenset({("o/r", 2)})
    assert freeze_month(ledger, "2026-11", cutoff=NOW, out=tmp_path, gh=gh, exclude=skip) is None


def test_the_committed_live_sets_are_unchanged():
    assert verify_frozen(LIVE_SETS) == []
