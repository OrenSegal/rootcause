"""The online monitor: deterministic sampling, delayed-label scoring, and regression checks
that can fail. The simulations check the alert itself: how often it fires with no change
(false alarms) and how often it catches a real drop (power)."""

import json
import random
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from conftest import SCENARIOS

from rootcause.adapters import monitor_github as mg
from rootcause.adapters import monitor_ledger as ledger_io
from rootcause.adapters.github_actions import GhCli, RawRun
from rootcause.adapters.heuristic import HeuristicProvider
from rootcause.adapters.rules import RulesEngine
from rootcause.application.monitor import (
    LEDGER_SCHEMA,
    LiveLabel,
    LiveVerdict,
    Scored,
    Stamp,
    detectable_drop,
    drop_p_value,
    evaluate,
    join,
    report_markdown,
    sampled,
    seam,
)
from rootcause.composition import monitor_pass, monitor_report

NOW = datetime(2026, 12, 1, tzinfo=UTC)
SHA = "7dbc2abc9ed851522c002de64453b89c599d58ce"


def verdict(run_id: int, days_ago: float, cls="change", commit="7dbc2abc9e", **kw) -> LiveVerdict:
    return LiveVerdict(
        repo="o/r", run_id=run_id, provider=kw.pop("provider", "rules"),
        failed_at=NOW - timedelta(days=days_ago), triaged_at=NOW, outcome="answered",
        truth_class=cls, commit=commit if cls == "change" else None, **kw,
    )  # fmt: skip


def lab(run_id: int, cls="change", commit=SHA) -> LiveLabel:
    return LiveLabel(
        repo="o/r", run_id=run_id, labelled_at=NOW, truth_class=cls,
        commit=commit if cls == "change" else None, reason="test",
    )  # fmt: skip


# --- sampling -------------------------------------------------------------------------


def test_sampling_is_deterministic_and_close_to_the_rate():
    picks = [sampled("o/r", i, 0.2) for i in range(20_000)]
    assert picks == [sampled("o/r", i, 0.2) for i in range(20_000)]
    assert 0.19 < sum(picks) / len(picks) < 0.21
    assert all(sampled("o/r", i, 1.0) for i in range(100))
    assert not any(sampled("o/r", i, 0.0) for i in range(100))


# --- scoring --------------------------------------------------------------------------


def test_a_change_verdict_must_name_the_guilty_commit():
    assert Scored(verdict=verdict(1, 1), label=lab(1)).correct is True
    assert Scored(verdict=verdict(1, 1, commit="89421994c3"), label=lab(1)).correct is False
    assert Scored(verdict=verdict(1, 1, commit="7dbc2"), label=lab(1)).correct is False  # too short
    assert Scored(verdict=verdict(1, 1, cls="not_change"), label=lab(1)).correct is False
    assert Scored(verdict=verdict(1, 1, cls="not_change"), label=lab(1, "not_change")).correct


def test_abstentions_and_undecided_labels_are_not_scored():
    abstained = verdict(1, 1).model_copy(update={"truth_class": None, "outcome": "no_answer"})
    assert Scored(verdict=abstained, label=lab(1)).correct is None
    dropped = lab(1).model_copy(update={"truth_class": None})
    assert Scored(verdict=verdict(1, 1), label=dropped).correct is None
    assert Scored(verdict=verdict(1, 1), label=None).correct is None


def test_a_later_row_replaces_an_earlier_one_and_providers_stay_apart():
    rows = join(
        [verdict(1, 1, cls="not_change"), verdict(1, 1), verdict(1, 1, provider="anthropic")],
        [lab(1, "not_change"), lab(1)],
        provider="rules",
    )
    assert len(rows) == 1 and rows[0].verdict.truth_class == "change" and rows[0].correct


# --- checks ---------------------------------------------------------------------------


def ledger(base_ok: float, cur_ok: float, n: int, seed: int = 0) -> list[Scored]:
    """n labelled change verdicts in each window, each right with the given rate."""
    rng = random.Random(seed)
    rows: list[Scored] = []
    for i in range(2 * n):
        current = i >= n
        ok = rng.random() < (cur_ok if current else base_ok)
        days = rng.uniform(0.1, 6.9) if current else rng.uniform(7.1, 34.9)
        v = verdict(i, days, commit="7dbc2abc9e" if ok else "89421994c3")
        rows.append(Scored(verdict=v, label=lab(i)))
    return rows


def status(rows: list[Scored], name: str, **kw) -> str:
    report = evaluate(rows, provider="rules", now=NOW, **kw)
    return next(c.status for c in report.checks if c.name == name)


def test_too_few_labels_is_insufficient_not_ok():
    assert status(ledger(0.9, 0.2, 10), "precision") == "insufficient"


def test_a_large_drop_alerts_and_no_drop_does_not():
    assert status(ledger(0.9, 0.55, 80), "precision") == "alert"
    assert status(ledger(0.85, 0.85, 80), "precision") == "ok"


def test_a_significant_but_small_drop_does_not_alert():
    # With many labels a 5-point drop is significant, but below min_drop it is not paged.
    rows = ledger(0.90, 0.85, 4000)
    assert status(rows, "precision", min_drop=0.10) == "ok"
    assert status(rows, "precision", min_drop=0.04) == "alert"


def test_false_alarm_rate_stays_near_alpha_and_power_is_real():
    sims = 300
    false_alarms = sum(
        status(ledger(0.85, 0.85, 60, seed=s), "precision", min_drop=0.0) == "alert"
        for s in range(sims)
    )
    caught = sum(
        status(ledger(0.85, 0.60, 60, seed=s), "precision") == "alert" for s in range(sims)
    )
    assert false_alarms / sims < 0.08
    assert caught / sims > 0.80


def test_detectable_drop_matches_the_test():
    mde = detectable_drop(0.85, 60, 60)
    assert mde is not None and 0.15 < mde < 0.18
    assert drop_p_value(51, 60, 51, 60) == pytest.approx(0.5)
    assert detectable_drop(0.85, 0, 60) is None


def test_abstention_jump_alerts_without_any_label():
    rows = []
    for i in range(60):
        current = i >= 30
        v = verdict(i, 3 if current else 20)
        if current and i % 2:
            v = v.model_copy(update={"truth_class": None, "outcome": "no_answer"})
        rows.append(Scored(verdict=v, label=None))
    assert status(rows, "abstain_rate") == "alert"


def test_a_stalled_labeller_alerts():
    rows = [Scored(verdict=verdict(i, 20), label=None) for i in range(10)]
    assert status(rows, "label_backlog") == "alert"
    rows = [Scored(verdict=verdict(i, 20), label=lab(i)) for i in range(10)]
    assert status(rows, "label_backlog") == "ok"


def test_report_markdown_names_every_check():
    report = evaluate(ledger(0.9, 0.5, 40), provider="rules", now=NOW)
    md = report_markdown(report)
    assert "ALERT" in md and "| precision | alert |" in md and "| abstain_rate | ok |" in md


# --- GitHub breaks --------------------------------------------------------------------


def run(i: int, concl: str, day: int, branch="feat", event="pull_request", attempt=1, sha=None):
    return {
        "id": i, "name": "ci", "event": event, "workflow_id": 1, "conclusion": concl,
        "head_sha": sha or f"{i:040d}", "head_branch": branch, "head_repository": "o/r",
        "created_at": f"2026-11-{day:02d}T00:00:00Z", "run_attempt": attempt,
        "html_url": f"https://github.com/o/r/actions/runs/{i}",
    }  # fmt: skip


def test_breaks_include_open_ones_and_only_the_first_red_of_a_streak():
    runs = [
        run(1, "success", 1), run(2, "failure", 2), run(3, "failure", 3), run(4, "success", 4),
        run(5, "failure", 5),  # still open
        run(6, "failure", 6, branch="dev", event="push"),  # push off the default branch
        run(7, "success", 7, branch="other", attempt=2),  # rerun passed
        run(8, "cancelled", 8),
    ]  # fmt: skip
    found = {b.run_id: b for b in mg.breaks(runs, "main")}
    assert set(found) == {2, 5, 7}
    b = found[2]
    assert b.fixed and b.fixed["id"] == 4 and b.green and b.green["id"] == 1
    assert found[5].fixed is None
    assert found[7].rerun


class FakeGh(GhCli):
    """A repository with one break on a pull-request branch; `fixed` opens it or closes it."""

    def __init__(self, fixed: bool, fix_files: list[str]) -> None:
        self.raw = RawRun.load(SCENARIOS / "023-sous-readme-table" / "raw")
        self.fixed, self.fix = fixed, fix_files
        self.fetched = 0
        super().__init__(runner=self._api)

    def _api(self, args: list[str]) -> str:
        if args[1] == "repos/o/r":
            return "main\n"
        runs = [run(1, "success", 1, sha="1" * 40), run(2, "failure", 2, sha=SHA)]
        if self.fixed:
            runs.append(run(3, "success", 3, sha="3" * 40))
        return "\n".join(json.dumps(r) for r in runs)

    def fetch(self, repo, run_id, *, base_sha=None, attempt=None, patches=False) -> RawRun:
        self.fetched += 1
        return self.raw

    def fix_files(self, repo, failed_sha, fixed_sha):
        return {"status": "ahead", "files": self.fix, "merges": []}


async def test_two_passes_triage_once_then_label(tmp_path: Path):
    path = tmp_path / "ledger.jsonl"
    engine = HeuristicProvider()
    first = await monitor_pass(
        "o/r", path, engine, since="2026-11-01", now=NOW, gh=FakeGh(False, [])
    )
    assert (first.breaks, first.triaged, first.labelled) == (1, 1, 0)

    gh = FakeGh(True, ["mods/handoff/hooks/register.ts"])
    second = await monitor_pass("o/r", path, engine, since="2026-11-01", now=NOW, gh=gh)
    assert (second.triaged, second.labelled) == (0, 1)

    third = await monitor_pass("o/r", path, engine, since="2026-11-01", now=NOW, gh=gh)
    assert (third.triaged, third.labelled) == (0, 0) and gh.fetched == 1

    verdicts, labels = ledger_io.read(path)
    assert len(verdicts) == 1 and len(labels) == 1
    assert labels[0].truth_class == "change" and labels[0].commit == SHA
    assert verdicts[0].provider == engine.name and verdicts[0].truth_class is not None
    scored = join(verdicts, labels)[0]
    assert scored.correct == (verdicts[0].commit == SHA[:10])
    report = monitor_report(path, provider=engine.name, now=NOW)
    assert report.baseline.verdicts == 1 and report.baseline.labelled == 1


async def test_rules_abstention_is_recorded_as_a_verdict(tmp_path: Path):
    path = tmp_path / "ledger.jsonl"
    done = await monitor_pass(
        "o/r", path, RulesEngine(), since="2026-11-01", now=NOW, gh=FakeGh(False, [])
    )
    (v,), _ = ledger_io.read(path)
    assert done.triaged == 1 and v.outcome == "no_answer" and v.truth_class is None


async def test_unsampled_breaks_are_never_fetched(tmp_path: Path):
    gh = FakeGh(True, [])
    done = await monitor_pass(
        "o/r", tmp_path / "l.jsonl", RulesEngine(), since="2026-11-01", now=NOW, gh=gh,
        sample=0.0,
    )  # fmt: skip
    assert done.sampled == 0 and gh.fetched == 0


def test_the_ledger_rejects_unknown_rows(tmp_path: Path):
    path = tmp_path / "l.jsonl"
    path.write_text('{"kind": "mystery"}\n')
    with pytest.raises(ValueError, match="unknown row kind"):
        ledger_io.read(path)


class FlakyFixGh(FakeGh):
    """The compare call fails, as a rate limit does."""

    def fix_files(self, repo, failed_sha, fixed_sha):
        raise subprocess.CalledProcessError(1, "gh")


async def test_a_failed_gh_call_keeps_the_verdict_and_retries_the_label(tmp_path: Path):
    path = tmp_path / "l.jsonl"
    done = await monitor_pass(
        "o/r", path, RulesEngine(), since="2026-11-01", now=NOW, gh=FlakyFixGh(True, [])
    )
    verdicts, labels = ledger_io.read(path)
    assert done.skipped == {"a gh call failed": 1}
    assert len(verdicts) == 1 and labels == []


class DeadLogsGh(FakeGh):
    """Eight breaks on eight branches, none with a log left."""

    def __init__(self) -> None:
        super().__init__(False, [])
        self.seen: list[int] = []

    def _api(self, args: list[str]) -> str:
        if args[1] == "repos/o/r":
            return "main\n"
        return "\n".join(
            json.dumps(run(i, "failure", i, branch=f"b{i}", sha=f"{i:040d}")) for i in range(1, 9)
        )

    def fetch(self, repo, run_id, *, base_sha=None, attempt=None, patches=False) -> RawRun:
        self.seen.append(run_id)
        return RawRun(run=self.raw.run, failed_log="", commits=[])


async def test_unreadable_breaks_are_read_newest_first_and_bounded(tmp_path: Path):
    gh = DeadLogsGh()
    await monitor_pass(
        "o/r", tmp_path / "l.jsonl", RulesEngine(), since="2026-11-01", now=NOW, gh=gh, max_new=2
    )
    assert gh.seen == [8, 7, 6, 5, 4, 3]


# --- stamp ----------------------------------------------------------------------------

BACKFILL = Path(__file__).resolve().parent.parent / "monitor-backfill" / "ledger.jsonl"


async def test_the_committed_backfill_ledger_reads_beside_stamped_rows(tmp_path: Path):
    old_verdicts, old_labels = ledger_io.read(BACKFILL)
    assert old_verdicts and all(v.schema_version == 1 and v.stamp is None for v in old_verdicts)

    path = tmp_path / "ledger.jsonl"
    path.write_text(BACKFILL.read_text())
    await monitor_pass(
        "o/r", path, RulesEngine(), since="2026-11-01", now=NOW, gh=FakeGh(False, [])
    )
    verdicts, labels = ledger_io.read(path)
    assert len(verdicts) == len(old_verdicts) + 1 and labels == old_labels
    new = verdicts[-1]
    assert new.schema_version == LEDGER_SCHEMA and new.stamp is not None
    assert new.stamp.rules_hash and len(new.stamp.rules_hash) == 12
    assert new.stamp.brief_hash is None and new.stamp.models == {}  # the rules use no model
    assert new.stamp.version and new.stamp.git_commit
    assert seam(new).startswith("no model rules ") and seam(old_verdicts[0]) == "unstamped"
    assert len(join(verdicts, labels)) == len(join(old_verdicts, old_labels)) + 1


def stamped(i: int, days: float, model: str, ok: bool, **kw) -> Scored:
    stamp = Stamp(models={"cheap": [model]}, version="0.4.0", rules_hash="r1", brief_hash="b1")
    v = verdict(i, days, commit="7dbc2abc9e" if ok else "89421994c3", rung="cheap", stamp=stamp)
    return Scored(verdict=v, label=lab(i))


def test_a_model_change_shows_as_a_seam_and_one_model_does_not():
    rows = [stamped(i, 20, "haiku-a", True) for i in range(30)]
    rows += [stamped(100 + i, 3, "haiku-b", i % 2 == 0) for i in range(30)]
    report = evaluate(rows, provider="rules", now=NOW)
    names = [w.name for w in report.by_stamp]
    assert names == ["cheap: haiku-a rules r1 brief b1", "cheap: haiku-b rules r1 brief b1"]
    assert [w.precision for w in report.by_stamp] == [1.0, 0.5]
    md = report_markdown(report)
    assert "| cheap: haiku-b rules r1 brief b1 | 30 | 0% | 30 | 50% (33%-67%) |" in md

    one = evaluate([r for r in rows if r.verdict.run_id < 100], provider="rules", now=NOW)
    assert one.by_stamp == [] and "stamp" not in report_markdown(one)


def test_rungs_are_not_seams():
    """A ladder serves each rung with its own model: that alone is not a change."""
    rules = verdict(1, 3, rung="rules", stamp=Stamp(rules_hash="r1", brief_hash="b1"))
    rows = [Scored(verdict=rules, label=None), stamped(2, 3, "haiku-a", True)]
    assert evaluate(rows, provider="rules", now=NOW).by_stamp == []


def test_detectable_drop_takes_alpha_and_power_as_parameters():
    default = detectable_drop(0.85, 60, 60)
    assert default == detectable_drop(0.85, 60, 60, z_alpha=1.644854, z_power=0.841621)
    stricter = detectable_drop(0.85, 60, 60, z_alpha=2.326348, z_power=1.281552)  # 0.01, 90%
    assert default is not None and stricter is not None and stricter > default


@pytest.mark.parametrize("rate", [0.0, 1.0])
def test_detectable_drop_at_the_extremes_is_a_floored_near_zero_not_an_error(rate):
    mde = detectable_drop(rate, 50, 50)
    assert (
        mde is not None and 0 < mde < 1e-5
    )  # variance floor: the approximation has no power claim


def test_detectable_drop_at_tiny_n_is_capped_at_one():
    assert detectable_drop(0.5, 1, 1) == 1.0
    assert detectable_drop(0.5, 1, 0) is None


def test_drop_p_value_with_all_labels_right_or_all_wrong_is_no_evidence():
    assert drop_p_value(60, 60, 60, 60) == 1.0  # pooled variance 0
    assert drop_p_value(0, 60, 0, 60) == 1.0
    assert drop_p_value(0, 0, 5, 10) == 1.0 and drop_p_value(5, 10, 0, 0) == 1.0


def test_drop_p_value_at_small_n_and_a_perfect_baseline():
    # 1 of 1 against 0 of 1: the largest possible drop, yet one label each carries little weight.
    assert 0.05 < drop_p_value(1, 1, 0, 1) < 0.1  # not an alert at the 0.05 bar
    # A perfect baseline and a clearly worse current rate with real n does alert.
    assert drop_p_value(100, 100, 80, 100) < 0.001
