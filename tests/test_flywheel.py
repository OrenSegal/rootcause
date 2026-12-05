"""The flywheel (docs/flywheel.md): the review queue, promotion of reviewed cases, the
versioned freeze, the grader check and the retrain gate. Every ledger here is fake."""

import csv
import importlib.util
import json
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml
from conftest import SCENARIOS
from test_monitor import FakeGh
from typer.testing import CliRunner

from rootcause import composition
from rootcause.adapters import benchmark_versions as bv
from rootcause.adapters import monitor_ledger as ledger_io
from rootcause.adapters.fixtures import load_case, load_scenario
from rootcause.adapters.github_actions import RawRun
from rootcause.adapters.heuristic import HeuristicProvider
from rootcause.adapters.rules import RulesEngine
from rootcause.application.agent import RunResult
from rootcause.application.diff import DiffReport, SideSummary
from rootcause.application.flywheel import (
    Manifest,
    PoolCase,
    VersionError,
    check_frozen,
    decide,
    gate_markdown,
    plan_version,
    queue,
    queue_markdown,
    reviewed_truth,
)
from rootcause.application.grader_check import MUTANTS, check
from rootcause.application.monitor import LiveLabel, LiveReview, LiveVerdict
from rootcause.composition import monitor_pass, monitor_promote, monitor_queue
from rootcause.domain.answers import Diagnosis, Outcome
from rootcause.interfaces.cli import app

# CI sets FORCE_COLOR and a narrow width; rich then splits option names in help text.
runner = CliRunner(
    env={"NO_COLOR": "1", "FORCE_COLOR": None, "GITHUB_ACTIONS": None, "COLUMNS": "200"}
)

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "benchmarks" / "ci"
NOW = datetime(2026, 12, 1, tzinfo=UTC)
SHA = "7dbc2abc9ed851522c002de64453b89c599d58ce"  # the one commit under test in RAW
RAW = SCENARIOS / "023-sous-readme-table" / "raw"


def verdict(run_id: int, cls="change", commit="7dbc2abc9e", provider="model", **kw) -> LiveVerdict:
    return LiveVerdict(
        repo=kw.pop("repo", "o/r"), run_id=run_id, provider=provider,
        failed_at=NOW - timedelta(days=1), triaged_at=NOW, outcome="answered",
        truth_class=cls, commit=commit if cls == "change" else None, **kw,
    )  # fmt: skip


def lab(run_id: int, cls="change", commit=SHA, reason="fix touched files of one commit", **kw):
    return LiveLabel(
        repo=kw.pop("repo", "o/r"), run_id=run_id, labelled_at=NOW, truth_class=cls,
        commit=commit if cls == "change" else None, reason=reason, **kw,
    )  # fmt: skip


def write_ledger(path: Path, rows) -> Path:
    ledger_io.append(path, rows)
    return path


# --- 1. the review queue -----------------------------------------------------------------


def test_queue_holds_wrong_labels_rule_disagreements_and_a_sample_of_correct_ones():
    rows = [
        verdict(1, commit="89421994c3"),  # wrong commit: labelled wrong
        verdict(2, rules_class="not_change"),  # right, but the rules said otherwise
        verdict(3),  # right and agrees with nobody's objection
        verdict(4, cls="not_change"),  # no label yet, agrees with rules
    ]
    labels = [lab(1), lab(2), lab(3)]
    items = queue(rows, labels, correct_rate=0.0)
    assert [(i.run_id, i.reasons) for i in items] == [
        (1, ["labelled wrong"]),
        (2, ["disagrees with rules"]),
    ]
    first = items[0]
    assert first.run_url == "https://github.com/o/r/actions/runs/1"
    assert first.label_class == "change" and first.label_reason == "fix touched files of one commit"
    # With the whole correct share, the right verdict comes in as a sample.
    assert {i.run_id for i in queue(rows, labels, correct_rate=1.0)} == {1, 2, 3}


def test_queue_reads_the_rules_providers_own_rows():
    rows = [verdict(1), verdict(1, provider="rules", cls="not_change"), verdict(2)]
    rows.append(verdict(2, provider="rules", commit="89421994c3"))  # same class, other commit
    items = queue(rows, [], correct_rate=0.0)
    assert [(i.run_id, i.provider, i.rules_class) for i in items] == [
        (1, "model", "not_change"),
        (2, "model", "change"),
    ]
    assert all(i.label_reason == "pending" for i in items)


def test_the_correct_sample_is_about_ten_percent_and_stable():
    rows = [verdict(i) for i in range(2000)]
    labels = [lab(i) for i in range(2000)]
    picked = [i.run_id for i in queue(rows, labels)]
    assert picked == [i.run_id for i in queue(rows, labels)]
    assert 160 < len(picked) < 240
    assert all(i.reasons == ["random correct sample"] for i in queue(rows, labels))


def test_a_reviewed_run_leaves_the_queue():
    review = LiveReview(repo="o/r", run_id=1, reviewed_at=NOW, verdict="right", note="checked")
    items = queue([verdict(1, commit="89421994c3")], [lab(1)], [review])
    assert items == []


def test_queue_markdown_links_the_run_and_shows_the_label_reason():
    md = queue_markdown(queue([verdict(1, commit="89421994c3", rule="one-commit")], [lab(1)]))
    assert "[o/r#1](https://github.com/o/r/actions/runs/1)" in md
    assert "change 89421994c3 (one-commit)" in md and "fix touched files of one commit" in md
    assert queue_markdown([]) == "The review queue is empty.\n"


def test_queue_command_reads_a_fake_ledger(tmp_path: Path):
    path = write_ledger(tmp_path / "l.jsonl", [verdict(1, commit="89421994c3"), lab(1)])
    out = runner.invoke(app, ["monitor", "queue", "--ledger", str(path)])
    assert out.exit_code == 0, out.output
    assert "labelled wrong" in out.output and "o/r#1" in out.output
    as_json = runner.invoke(app, ["monitor", "queue", "--ledger", str(path), "--json"])
    assert json.loads(as_json.output)[0]["run_id"] == 1


async def test_a_monitor_pass_records_the_rules_answer_the_category_and_the_raw_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    path, raw_dir = tmp_path / "l.jsonl", tmp_path / "raw"
    gh = FakeGh(True, ["mods/handoff/hooks/register.ts"])
    await monitor_pass(
        "o/r", path, HeuristicProvider(), since="2026-11-01", now=NOW, gh=gh, raw_dir=raw_dir
    )
    (v,), (label,) = ledger_io.read(path)
    assert label.category == "bad_code_deploy" and label.truth_class == "change"
    assert (v.rules_class, v.rules_commit) == (None, None)  # the rules abstain on this run
    assert ledger_io.load_raw(raw_dir, "o/r", 2) is not None

    class Answering(RulesEngine):
        async def investigate(self, case, *, events):
            answer = Diagnosis(
                category="infrastructure", service="sous", summary="runner fault",
                evidence=[case.store.logs[0].id], recommended_action="re-run", confidence=0.5,
            )  # fmt: skip
            return RunResult[Diagnosis](
                run_id="r", agent="rules", outcome=Outcome.ANSWERED, answer=answer, steps=1,
                tool_calls=[], cost_usd=0.0, wall_ms=0.0,
            )  # fmt: skip

    monkeypatch.setattr(composition, "RulesEngine", Answering)
    other = tmp_path / "l2.jsonl"
    await monitor_pass("o/r", other, HeuristicProvider(), since="2026-11-01", now=NOW, gh=gh)
    (v,), _ = ledger_io.read(other)
    assert v.truth_class == "change" and (v.rules_class, v.rules_commit) == ("not_change", None)
    assert [i.reasons for i in monitor_queue(other, correct_rate=0.0)] == [["disagrees with rules"]]


# --- 2. promote ------------------------------------------------------------------------


def promote_setup(tmp_path: Path, label: LiveLabel | None) -> tuple[Path, Path]:
    ledger = tmp_path / "monitor" / "ledger.jsonl"
    write_ledger(ledger, [verdict(42), *([label] if label else [])])
    ledger_io.save_raw(tmp_path / "monitor" / "raw", "o/r", 42, RawRun.load(RAW))
    return ledger, tmp_path / "candidates"


def test_reviewed_truth_rules():
    review = LiveReview(repo="o/r", run_id=1, reviewed_at=NOW, verdict="right", note="ok")
    truth = reviewed_truth(review, lab(1, category="config_change"))
    assert not isinstance(truth, str)
    assert (truth.truth_class, truth.category, truth.label_source) == (
        "change",
        "config_change",
        "rule",
    )
    rerun = lab(1, cls="not_change", reason="a rerun of the same commit passed")
    truth = reviewed_truth(review, rerun)
    assert not isinstance(truth, str) and truth.label_source == "rerun" and truth.commit is None
    assert "no automatic label" in str(reviewed_truth(review, None))
    wrong = review.model_copy(update={"verdict": "wrong"})
    assert "--truth-class" in str(reviewed_truth(wrong, lab(1)))
    bad = wrong.model_copy(update={"truth_class": "change", "category": "infrastructure"})
    assert "not a change category" in str(reviewed_truth(bad, lab(1)))
    no_commit = wrong.model_copy(update={"truth_class": "change"})
    assert "--commit" in str(reviewed_truth(no_commit, lab(1)))


def test_promote_right_writes_a_class_graded_scenario_and_a_verdicts_row(tmp_path: Path):
    ledger, cands = promote_setup(tmp_path, lab(42, category="bad_code_deploy"))
    done = monitor_promote(
        ledger, 42, verdict="right", note="fix touched register.ts", now=NOW, candidates=cands
    )
    assert done.case_id == "ci-r-42" and done.scenario is not None
    case = load_case(Path(done.scenario))
    truth = case.scenario.truth
    assert truth is not None and truth.grading == "class" and truth.category == "bad_code_deploy"
    assert truth.required_evidence_any == ["7dbc2abc9e"] and case.scenario.id == "ci-r-42"
    assert (Path(done.scenario) / "logs.jsonl.gz").exists()
    assert (cands / "provenance" / "ci-r-42" / "run.json.gz").exists()
    (row,) = bv.read_rows(cands / "verdicts.csv")
    header = (BENCH / "verdicts.csv").read_text().splitlines()[0]
    assert (cands / "verdicts.csv").read_text().splitlines()[0] == header
    assert row | {"note": ""} == {
        "case_id": "ci-r-42", "repo": "o/r", "round": "monitor", "verdict": "right",
        "duplicate_of": "", "table_class": "change", "table_category": "bad_code_deploy",
        "table_commit": "7dbc2abc9e", "label_source": "rule", "note": "",
    }  # fmt: skip
    (review,) = ledger_io.read_reviews(ledger)
    assert review.verdict == "right" and review.note == "fix touched register.ts"
    assert monitor_queue(ledger, correct_rate=1.0) == []  # reviewed, so out of the queue


def test_promote_wrong_takes_the_reviewers_truth(tmp_path: Path):
    ledger, cands = promote_setup(tmp_path, lab(42))
    done = monitor_promote(
        ledger, 42, verdict="wrong", note="the runner ran out of disk", now=NOW,
        candidates=cands, truth_class="not_change", category="infrastructure",
    )  # fmt: skip
    assert done.truth is not None and done.truth.label_source == "review"
    truth = load_scenario(Path(done.scenario or "")).truth
    assert truth is not None and truth.category == "infrastructure"
    assert truth.required_evidence_any and all(
        e.startswith("log-") for e in truth.required_evidence_any
    )
    (row,) = bv.read_rows(cands / "verdicts.csv")
    assert (row["verdict"], row["label_source"], row["table_class"]) == (
        "wrong",
        "review",
        "not_change",
    )


def test_promote_uncertain_records_the_review_and_writes_no_case(tmp_path: Path):
    ledger, cands = promote_setup(tmp_path, lab(42))
    done = monitor_promote(
        ledger, 42, verdict="uncertain", note="log expired", now=NOW, candidates=cands
    )
    assert done.truth is None and done.scenario is None
    assert not (cands / "ci-r-42").exists()
    (row,) = bv.read_rows(cands / "verdicts.csv")
    assert row["verdict"] == "uncertain" and not bv.has_label(row)
    assert len(ledger_io.read_reviews(ledger)) == 1


@pytest.mark.parametrize(
    ("label", "kwargs", "error"),
    [
        (None, {"verdict": "right"}, "no automatic label"),
        (lab(42), {"verdict": "wrong"}, "--truth-class"),
        (
            lab(42),
            {"verdict": "wrong", "truth_class": "change", "commit": "89421994c3"},
            "not exactly one commit under test",
        ),
        (lab(42), {"verdict": "right", "note": " "}, "needs a note"),
        (lab(42), {"verdict": "right", "run_id": 7}, "no verdict"),
    ],
)
def test_promote_writes_nothing_when_the_review_cannot_become_a_case(
    tmp_path: Path, label, kwargs, error
):
    ledger, cands = promote_setup(tmp_path, label)
    before = ledger.read_text()
    args = {"note": "checked", "now": NOW, "candidates": cands} | kwargs
    with pytest.raises(ValueError, match=error):
        monitor_promote(ledger, args.pop("run_id", 42), **args)
    assert ledger.read_text() == before and not cands.exists()


def test_promote_needs_the_saved_run(tmp_path: Path):
    ledger = write_ledger(tmp_path / "l.jsonl", [verdict(42), lab(42)])
    with pytest.raises(ValueError, match="no saved run"):
        monitor_promote(ledger, 42, verdict="right", note="ok", now=NOW, candidates=tmp_path / "c")


def test_promote_command(tmp_path: Path):
    ledger, cands = promote_setup(tmp_path, lab(42))
    args = ["monitor", "promote", "42", "--ledger", str(ledger), "--candidates", str(cands)]
    ok = runner.invoke(app, [*args, "--verdict", "right", "--note", "checked the fix"])
    assert ok.exit_code == 0, ok.output
    assert json.loads(ok.output)["case_id"] == "ci-r-42"
    bad = runner.invoke(app, [*args, "--verdict", "wrong", "--note", "x"])
    assert bad.exit_code != 0 and "--truth-class" in bad.output


# --- 3. versioned freeze ------------------------------------------------------------------


def pool(cid: str, repo: str, split=None, cls="change") -> PoolCase:
    return PoolCase(id=cid, repo=repo, truth_class=cls, path=f"x/{cid}", sha256=cid, split=split)


def test_plan_version_keeps_splits_and_sends_new_repositories_to_heldout():
    v1 = plan_version(None, [pool("a1", "o/a", "train"), pool("b1", "o/b", "heldout")])
    assert (v1.version, v1.previous) == (1, None)
    v2 = plan_version(
        v1, [pool("a2", "o/A"), pool("c1", "o/c"), pool("d1", "o/d")], train_repos=["o/d"]
    )
    assert {c.id: c.split for c in v2.cases} == {
        "a1": "train", "a2": "train", "b1": "heldout", "c1": "heldout", "d1": "train",
    }  # fmt: skip
    assert {c.id: c.added_in for c in v2.cases}["a2"] == 2
    assert check_frozen(v1, v2) == []


def test_plan_version_refuses_to_move_or_repeat():
    v1 = plan_version(None, [pool("a1", "o/a", "train"), pool("b1", "o/b", "heldout")])
    with pytest.raises(VersionError, match="cannot move to train"):
        plan_version(v1, [pool("b2", "o/b")], train_repos=["o/b"])
    with pytest.raises(VersionError, match="already in version 1"):
        plan_version(v1, [pool("a1", "o/a")])
    with pytest.raises(VersionError, match="is in heldout, not train"):
        plan_version(v1, [pool("b2", "o/b", "train")])
    moved = v1.model_copy(
        update={"cases": [c.model_copy(update={"split": "heldout"}) for c in v1.cases]}
    )
    assert check_frozen(v1, moved) == ["a1: moved from train to heldout"]
    assert sorted(check_frozen(v1, Manifest(version=2, previous=1, cases=[]))) == [
        "a1: dropped",
        "b1: dropped",
    ]


def tiny_bench(tmp_path: Path) -> Path:
    """A benchmark with two dev cases (one repository) and two test cases (another)."""
    bench = tmp_path / "benchmarks" / "ci"
    labels = list(csv.DictReader((BENCH / "labels.csv").open()))
    keep = [r for r in labels if r["repo"] == "vega/altair"][:2]
    keep += [r for r in labels if r["split"] == "test"][:2]
    for r in keep:
        shutil.copytree(BENCH / r["split"] / r["id"], bench / r["split"] / r["id"])
    with (bench / "labels.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(labels[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(keep)
    return bench


def add_candidate(tmp_path: Path, bench: Path, repo: str, run_id: int) -> str:
    ledger = tmp_path / f"m{run_id}" / "ledger.jsonl"
    write_ledger(ledger, [verdict(run_id, repo=repo), lab(run_id, repo=repo)])
    ledger_io.save_raw(ledger.parent / "raw", repo, run_id, RawRun.load(RAW))
    done = monitor_promote(
        ledger, run_id, verdict="right", note="ok", now=NOW, candidates=bench / "candidates"
    )
    return done.case_id


def test_freeze_seeds_v1_then_adds_reviewed_candidates_without_moving_anything(tmp_path: Path):
    bench = tiny_bench(tmp_path)
    v1, excluded = bv.freeze_version(bench, tmp_path)
    assert excluded == [] and [len(v1.split("train")), len(v1.split("heldout"))] == [2, 2]
    assert all(c.path.startswith(("benchmarks/ci/dev/", "benchmarks/ci/test/")) for c in v1.cases)
    with pytest.raises(VersionError, match="never rewritten"):
        (bench / "v2").mkdir()
        bv.freeze_version(bench, tmp_path)
    (bench / "v2").rmdir()

    known = add_candidate(tmp_path, bench, "vega/altair", 101)  # a train repository
    new = add_candidate(tmp_path, bench, "new/repo", 102)  # a new repository
    chosen = add_candidate(tmp_path, bench, "fresh/one", 103)  # new, sent to train on purpose
    unsure = tmp_path / "m104" / "ledger.jsonl"
    write_ledger(unsure, [verdict(104), lab(104)])
    monitor_promote(
        unsure, 104, verdict="uncertain", note="?", now=NOW, candidates=bench / "candidates"
    )
    v2, excluded = bv.freeze_version(bench, tmp_path, train_repos=["fresh/one"])
    split = {c.id: c.split for c in v2.cases}
    assert (split[known], split[new], split[chosen]) == ("train", "heldout", "train")
    assert excluded == [("ci-r-104", "verdict uncertain")]
    assert check_frozen(v1, v2) == []
    assert (bench / "v2" / "cases" / new / "scenario.yaml").exists()
    assert not (bench / "candidates" / new).exists()
    assert bv.read_rows(bench / "candidates" / "verdicts.csv") == []
    assert len(bv.read_rows(bench / "v2" / "verdicts.csv")) == 4
    assert bv.read_manifest(bench) == v2 and bv.read_manifest(bench, 1) == v1

    links = bv.materialize(v2, "heldout", tmp_path, tmp_path / "work" / "heldout")
    assert sorted(p.name for p in links) == sorted(c.id for c in v2.split("heldout"))
    assert all(p.is_symlink() and (p / "scenario.yaml").exists() for p in links)

    # An edit to a frozen case is caught, both when linking and when freezing again.
    edited = tmp_path / v1.split("train")[0].path / "metrics.json"
    edited.write_text(edited.read_text() + "\n")
    with pytest.raises(VersionError, match="changed"):
        bv.materialize(v2, "train", tmp_path, tmp_path / "work" / "train")
    with pytest.raises(VersionError, match="frozen cases changed"):
        bv.freeze_version(bench, tmp_path)


def test_freeze_script_version_dry_run_on_the_real_benchmark(capsys):
    path = ROOT / "scripts" / "freeze_ci_benchmark.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.cli(["version", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "dry run: nothing written" in out
    manifest = bv.read_manifest(BENCH)
    if manifest is None:  # before v1 is committed, the dry run plans it from dev and test
        assert "v1 train: 51 cases" in out and "v1 heldout: 117 cases" in out


def test_the_committed_v1_matches_the_first_freeze():
    v1 = bv.read_manifest(BENCH, 1)
    assert v1 is not None
    labels = {r["id"]: r for r in csv.DictReader((BENCH / "labels.csv").open())}
    assert {c.id for c in v1.cases} == set(labels)
    for c in v1.cases:
        assert c.split == {"dev": "train", "test": "heldout"}[labels[c.id]["split"]]
        assert c.sha256 == bv.case_hash(ROOT / c.path), f"{c.id} changed since v1"
    assert not {c.repo for c in v1.split("train")} & {c.repo for c in v1.split("heldout")}


# --- 4. the grader check and the gate --------------------------------------------------


def test_the_grader_can_fail_on_real_cases_and_a_blind_grader_is_caught():
    cases = [load_case(p) for p in sorted((BENCH / "dev").iterdir())]
    result = check(cases)
    assert result.oracle_passed == result.cases == 51 and result.can_fail
    assert "Can the grader fail? yes" in result.markdown()
    # With no change case that has a second commit, the wrong-commit defect cannot be tried.
    # Untried is not killed: the check then says the grader is not shown to fail.
    single = [c for c in cases if len(c.store.deploys) == 1][:6]
    assert {m.name: m.verdict for m in check(single).mutants}["blame another commit"] == "not run"
    assert not check(single).can_fail
    # A "mutant" that changes nothing is what a grader that cannot fail looks like.
    blind = check(cases, {**MUTANTS, "no defect": lambda case, right: (right, 1)})
    assert not blind.can_fail
    assert {m.name: m.verdict for m in blind.mutants}["no defect"] == "survived"


def side(rate: float) -> SideSummary:
    return SideSummary(
        label="x", runs=10, pass_rate=rate, ci_low=0, ci_high=1, cost_per_solved=None
    )


def report(a: float, b: float, lo: float, hi: float) -> DiffReport:
    return DiffReport(
        a=side(a), b=side(b), cases=10, dropped=0, gap=100 * (b - a), gap_low=lo, gap_high=hi,
        b_wins=3, a_wins=1, sign_p=0.3, mde80=10.0, cases_for_gap=None, verdict="no_difference",
    )  # fmt: skip


def test_gate_promotes_only_when_every_preregistered_rule_holds():
    good = report(0.5, 0.7, 2.0, 30.0)
    by_class = {"change": report(0.6, 0.8, 1.0, 30.0), "not_change": report(0.4, 0.5, -5.0, 20.0)}
    assert decide(good, by_class, grader_can_fail=True).verdict == "promote"
    # Rule 2: the interval of the paired gap includes 0.
    assert decide(report(0.5, 0.7, -1.0, 30.0), by_class).verdict == "keep current"
    # Rule 3: a trade. One class is worse with its whole interval below 0.
    trade = by_class | {"not_change": report(0.5, 0.2, -40.0, -5.0)}
    d = decide(good, trade)
    assert d.verdict == "keep current"
    assert [c.name for c in d.checks if not c.ok] == [
        "balanced accuracy higher",
        "not_change not below 0",
    ]
    # A class the held-out split cannot see does not pass.
    assert decide(good, {"change": by_class["change"]}).verdict == "keep current"
    # A grader that cannot fail blocks promotion.
    assert decide(good, by_class, grader_can_fail=False).verdict == "keep current"
    assert "| paired interval above 0 | yes |" in gate_markdown(decide(good, by_class))


def load_gate_script():
    path = ROOT / "scripts" / "retrain_and_gate.py"
    spec = importlib.util.spec_from_file_location(path.stem, path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_gate_script_builds_data_from_train_only_and_stops_on_a_shared_repo(tmp_path: Path):
    mod = load_gate_script()
    bench = tiny_bench(tmp_path)
    v1, _ = bv.freeze_version(bench, tmp_path)
    counts = mod.build_dataset(v1, tmp_path, tmp_path / "data")
    assert sum(counts.values()) == 2 and counts["val"] >= 1
    rows = [json.loads(x) for x in (tmp_path / "data" / "train.jsonl").read_text().splitlines()]
    rows += [json.loads(x) for x in (tmp_path / "data" / "val.jsonl").read_text().splitlines()]
    assert {r["repo"] for r in rows} == {"vega/altair"}
    assert [m["role"] for m in rows[0]["messages"]] == ["system", "user", "assistant"]
    leak = v1.model_copy(
        update={
            "cases": [*v1.cases, v1.split("heldout")[0].model_copy(update={"repo": "vega/altair"})]
        }
    )
    with pytest.raises(SystemExit, match="both splits"):
        mod.build_dataset(leak, tmp_path, tmp_path / "data2")


def test_the_gate_runs_rootcause_diff_on_a_real_sweep(tmp_path: Path):
    """End to end without a model server: both configs are the heuristic provider, so the
    candidate equals the current one and the gate must keep the current adapter."""
    mod = load_gate_script()
    bench = tiny_bench(tmp_path)
    v1, _ = bv.freeze_version(bench, tmp_path)
    cases = tmp_path / "cases"
    for c in [*v1.cases]:
        shutil.copytree(tmp_path / c.path, cases / c.id)
    spec = mod.sweep_spec(cases, "base")
    for cfg in spec["configs"]:
        cfg |= {"provider": "heuristic", "model": "heuristic"}
    (tmp_path / "s.yaml").write_text(yaml.safe_dump(spec))
    results = tmp_path / "results"
    out = runner.invoke(app, ["sweep", str(tmp_path / "s.yaml"), "--out", str(results)])
    assert out.exit_code == 0, out.output
    decision, record = mod.gate(v1, results, cases)
    assert decision.verdict == "keep current"
    assert record["diff_all"]["gap"] == 0 and record["grader"]["cases"] == 4
    assert {c.name for c in decision.checks} >= {"paired interval above 0", "grader can fail"}
