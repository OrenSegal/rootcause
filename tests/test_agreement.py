"""Offline-online agreement on synthetic ledgers: no drift, linear drift, a step change, and
too little data. Counts per window are exact, so each expected value is arithmetic."""

import json
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from rootcause.adapters import benchmark_versions as bv
from rootcause.adapters import monitor_ledger as ledger_io
from rootcause.application.agreement import (
    OfflineScore,
    evaluate,
    offline_score,
    outcomes,
    report_markdown,
)
from rootcause.application.flywheel import VersionError
from rootcause.application.monitor import LiveLabel, LiveReview, LiveVerdict
from rootcause.application.stats import kendall_tau, n_for_rate_gap
from rootcause.interfaces.cli import app

ROOT = Path(__file__).resolve().parent.parent
FREEZE = datetime(2026, 1, 5, tzinfo=UTC)
WEEK = timedelta(days=7)


def offline(rate: float = 0.9, lo: float = 0.85, hi: float = 0.95, **kw) -> OfflineScore:
    fields = {"config": "rules", "provider": "rules", "version": 1, "source": "synthetic"}
    fields.update(kw)
    return OfflineScore(
        cases=100, runs=100, passes=round(100 * rate), rate=rate, ci_low=lo, ci_high=hi,
        **fields,
    )  # fmt: skip


def ledger(weeks: list[tuple[int, int]], provider: str = "rules", first_id: int = 0):
    """(labelled, correct) per week after FREEZE. Correct verdicts say not_change, wrong
    ones say change; every label says not_change."""
    verdicts, labels = [], []
    run = first_id
    for w, (n, correct) in enumerate(weeks):
        for i in range(n):
            run += 1
            at = FREEZE + w * WEEK + timedelta(hours=1 + i % 100)
            ok = i < correct
            verdicts.append(
                LiveVerdict(
                    repo="o/r", run_id=run, provider=provider, failed_at=at, triaged_at=at,
                    outcome="answered", truth_class="not_change" if ok else "change",
                    commit=None if ok else "abcdef1234",
                )
            )  # fmt: skip
            labels.append(
                LiveLabel(
                    repo="o/r", run_id=run, labelled_at=at, truth_class="not_change",
                    reason="synthetic",
                )
            )  # fmt: skip
    return verdicts, labels


def run(weeks, off=None, **kw):
    v, lab = ledger(weeks)
    now = FREEZE + len(weeks) * WEEK
    return evaluate(outcomes(v, lab), [off or offline()], {1: FREEZE}, now=now, **kw)


def test_no_drift_finds_no_half_life() -> None:
    r = run([(100, 90)] * 10)
    s = r.segments[0]
    assert s.status == "no_drift"
    assert s.half_life_weeks is None and s.first_outside_weeks is None
    assert s.fit is not None and s.fit.slope_per_week == pytest.approx(0, abs=1e-12)
    assert all(w.gap == pytest.approx(0) for w in s.windows)
    assert r.labelled == 1000


def test_linear_drift_half_life_from_the_fit() -> None:
    # live = 0.90 - 0.02 * week index = 0.91 - 0.02 * t at the window midpoint t, so the
    # fitted gap is +0.01 - 0.02 t and reaches the offline lower edge (-0.05) at t = 3.0.
    r = run([(400, 360 - 8 * w) for w in range(10)])
    s = r.segments[0]
    assert s.status == "drift"
    assert s.fit is not None
    assert s.fit.slope_per_week == pytest.approx(-0.02)
    assert s.fit.intercept == pytest.approx(0.01)
    assert s.half_life_weeks == pytest.approx(3.0)
    assert not s.extrapolated
    # The first window whose live Wilson interval clears 0.85: week 5 (live 0.80, upper
    # 0.838). Week 4 (live 0.82) still reaches 0.858.
    assert s.first_outside_weeks == 5


def test_step_change_first_outside_at_the_step() -> None:
    r = run([(100, 90)] * 5 + [(100, 60)] * 5)
    s = r.segments[0]
    assert s.status == "drift"
    assert s.first_outside_weeks == 5
    assert [w.outside for w in s.windows] == [False] * 5 + [True] * 5
    # A step is not a line: the fit still sees a significant slope, and the dispersion
    # (far above 1) says the line fits badly. The empirical week is the answer to read.
    assert s.fit is not None and s.fit.significant and s.fit.dispersion > 1


def test_too_little_data_says_what_it_needs() -> None:
    r = run([(10, 9), (12, 11)])
    s = r.segments[0]
    assert s.status == "insufficient"
    assert s.fit is None and s.half_life_weeks is None
    need = s.need
    assert need.effect == pytest.approx(0.05)
    # Variance taken at 0.85: (2.802 * sqrt(0.85 * 0.15) / 0.05)^2 = 400.4.
    assert need.labels_per_window == n_for_rate_gap(0.9, 0.05) == 401
    assert need.have_labels == 22 and need.have_windows == 0
    assert need.labels_per_week == pytest.approx(11.0)
    assert need.weeks == 146  # 4 windows x 401 labels at 11 labels a week
    assert "not enough data" in s.detail
    md = report_markdown(r)
    assert "401 labels" in md and "too few" in md


def test_empty_ledger_is_insufficient_without_a_rate() -> None:
    r = evaluate([], [offline()], {1: FREEZE}, now=FREEZE + 3 * WEEK)
    s = r.segments[0]
    assert s.status == "insufficient" and s.need.weeks is None and r.labelled == 0


def test_human_review_overrides_the_derived_label() -> None:
    v, lab = ledger([(3, 3)])
    at = FREEZE + timedelta(days=1)
    reviews = [
        LiveReview(
            repo="o/r", run_id=1, reviewed_at=at, verdict="wrong", note="n",
            truth_class="change", commit="abcdef1234",
        ),
        LiveReview(repo="o/r", run_id=2, reviewed_at=at, verdict="uncertain", note="n"),
        LiveReview(repo="o/r", run_id=3, reviewed_at=at, verdict="right", note="n"),
    ]  # fmt: skip
    got = {o.run_id: (o.correct, o.source) for o in outcomes(v, lab, reviews)}
    assert got == {1: (False, "human"), 2: (None, None), 3: (True, "human")}


def test_abstention_counts_as_wrong() -> None:
    v, lab = ledger([(1, 1)])
    v[0] = v[0].model_copy(update={"truth_class": None, "outcome": "no_answer"})
    assert outcomes(v, lab)[0].correct is False


def test_rank_agreement_between_configs() -> None:
    good, _ = ledger([(50, 45)] * 4, provider="a")
    bad, _ = ledger([(50, 30)] * 4, provider="b", first_id=1000)
    _, labels_a = ledger([(50, 45)] * 4)
    _, labels_b = ledger([(50, 30)] * 4, first_id=1000)
    live = outcomes(good + bad, labels_a + labels_b)
    offs = [
        offline(config="a", provider="a", rate=0.9),
        offline(config="b", provider="b", rate=0.6, lo=0.5, hi=0.7),
    ]
    r = evaluate(live, offs, {1: FREEZE}, now=FREEZE + 4 * WEEK)
    assert [k.tau for k in r.ranks] == [1.0] * 5  # pooled, then 4 windows
    # Swap the offline order: every window disagrees.
    offs[0], offs[1] = offs[0].model_copy(update={"rate": 0.5}), offs[1]
    r = evaluate(live, offs, {1: FREEZE}, now=FREEZE + 4 * WEEK)
    assert r.ranks[0].tau == -1.0


def test_segments_end_at_the_next_freeze() -> None:
    v, lab = ledger([(30, 27)] * 6)
    offs = [offline(version=1), offline(version=2)]
    r = evaluate(outcomes(v, lab), offs, {1: FREEZE, 2: FREEZE + 3 * WEEK}, now=FREEZE + 6 * WEEK)
    first, second = r.segments
    assert first.until == FREEZE + 3 * WEEK and len(first.windows) == 3
    assert second.frozen_at == FREEZE + 3 * WEEK and len(second.windows) == 3


def test_missing_freeze_date_is_an_error() -> None:
    with pytest.raises(ValueError, match="no freeze date"):
        evaluate([], [offline(version=2)], {1: FREEZE}, now=FREEZE)


def test_offline_score_uses_case_clusters() -> None:
    s = offline_score("c", "p", 1, "x", {"a": [True, True], "b": [False], "c": [True]})
    assert (s.passes, s.runs, s.cases, s.rate) == (3, 4, 3, 0.75)
    assert 0 <= s.ci_low <= s.rate <= s.ci_high <= 1


def test_kendall_tau_b() -> None:
    assert kendall_tau([1, 2, 3], [10, 20, 30]) == 1.0
    assert kendall_tau([1, 2, 3], [30, 20, 10]) == -1.0
    assert kendall_tau([1, 1], [1, 1]) is None
    assert kendall_tau([1, 2, 3, 4], [1, 2, 4, 3]) == pytest.approx(4 / 6)
    with pytest.raises(ValueError):
        kendall_tau([1], [1, 2])


def test_n_for_rate_gap_needs_runs_at_100_percent() -> None:
    assert n_for_rate_gap(1.0, 0.05) > 1
    with pytest.raises(ValueError):
        n_for_rate_gap(0.9, 0)


# --- adapters ------------------------------------------------------------------------------


def _manifest(bench: Path, version: int, ids: list[str]) -> None:
    cases = [
        {"id": i, "repo": "o/r", "split": "train", "truth_class": "change", "path": f"x/{i}",
         "sha256": "0", "added_in": 1}
        for i in ids
    ]  # fmt: skip
    out = bench / f"v{version}"
    out.mkdir(parents=True)
    prev = version - 1 or None
    (out / "manifest.json").write_text(
        json.dumps({"version": version, "previous": prev, "cases": cases})
    )


def test_version_of_is_the_first_version_holding_every_case(tmp_path: Path) -> None:
    _manifest(tmp_path, 1, ["a", "b"])
    _manifest(tmp_path, 2, ["a", "b", "c"])
    assert bv.version_of(tmp_path, ["a"]) == 1
    assert bv.version_of(tmp_path, ["a", "c"]) == 2
    with pytest.raises(VersionError):
        bv.version_of(tmp_path, ["z"])


def test_frozen_at_reads_the_commit_that_added_the_manifest(tmp_path: Path) -> None:
    _manifest(tmp_path, 1, ["a"])
    with pytest.raises(VersionError):
        bv.frozen_at(tmp_path, 1)  # not a git checkout
    env = {
        "GIT_AUTHOR_DATE": "2026-02-03T04:05:06+00:00",
        "GIT_COMMITTER_DATE": "2026-02-03T04:05:06+00:00",
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t", "PATH": "/usr/bin:/bin", "HOME": str(tmp_path),
    }  # fmt: skip
    for cmd in (["init", "-q"], ["add", "."], ["commit", "-qm", "v1"]):
        subprocess.run(["git", *cmd], cwd=tmp_path, env=env, check=True)
    assert bv.frozen_at(tmp_path, 1) == datetime(2026, 2, 3, 4, 5, 6, tzinfo=UTC)


# --- CLI -----------------------------------------------------------------------------------


def test_cli_reports_not_enough_data_on_a_real_sweep(tmp_path: Path) -> None:
    runner = CliRunner(
        env={"NO_COLOR": "1", "FORCE_COLOR": None, "GITHUB_ACTIONS": None, "COLUMNS": "200"}
    )
    sweep = ROOT / "results/sweeps/ci-dev-pilot-2026-11-23"
    v, lab = ledger([(5, 5)], provider="opus")
    ledger_io.append(tmp_path / "ledger.jsonl", [*v, *lab])
    args = [
        "agreement", "--offline", f"{sweep}:opus-5.5-high=opus", "--ledger",
        str(tmp_path / "ledger.jsonl"), "--bench", str(ROOT / "benchmarks/ci"),
        "--frozen-at", "1=2026-01-05",
    ]  # fmt: skip
    res = runner.invoke(app, args)
    assert res.exit_code == 0, res.output
    assert "not enough data" in res.output
    assert "50/51 runs over 51 cases" in res.output
    res = runner.invoke(app, [*args, "--json"])
    body = json.loads(res.output)
    assert body["labelled"] == 5 and body["segments"][0]["offline"]["version"] == 1
    bad = runner.invoke(app, [*args[:-1], "1:2026"])
    assert bad.exit_code != 0 and "VERSION=ISO-DATE" in bad.output
