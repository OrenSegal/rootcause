"""OpenRCA and RCAEval: loading one case into a `Case`, and grading with each benchmark's
own published scoring.

The fixtures under tests/fixtures/{openrca,rcaeval} are hand-made, a few rows each, in
the shapes upstream documents (no upstream data file is copied here):
- openrca/*/query.csv: columns written by microsoft/OpenRCA main/generate.py
  (task_index, instruction, scoring_points; scoring-point lines from
  main/task_specification.json). record.csv: the timestamp, component, reason and
  datetime columns generate.py reads; the other column names are a guess.
- openrca/*/telemetry/<date>/{metric,trace,log}/*.csv: the headers and sample rows in
  rca/baseline/rca_agent/prompt/basic_prompt_{Bank,Market,Telecom}.py.
- openrca/agent-Bank.csv: the columns rca/run_agent_standard.py writes for RCA-Agent's
  predictions (row_id, task_index, instruction, prediction, groundtruth, passed, failed,
  score), the shape of the archived rca/archive/agent-*.csv.
- rcaeval/RE2-OB/<service>_<fault>/<n>/: the layout RCAEval/benchmark/datasets.py reads
  (case_labels, metric_files). simple_metrics.csv is wide with a `time` column
  (main.py); logs.csv columns from the Hugging Face card and RCAEval/agent/toolkit.py;
  traces.csv: the RE2-OB header and row shapes as downloaded from Zenodo 14590730
  (2026-12-11): the entry service is `frontendservice` there, `frontend` in metrics.
"""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from rootcause.adapters.heuristic import HeuristicProvider
from rootcause.adapters.rca_benchmarks import (
    MAX_POINTS,
    _roots_from_orphans,
    _thin,
    load_openrca_case,
    load_rcaeval_case,
    openrca_cases,
    rcaeval_cases,
    rescore_openrca,
)
from rootcause.adapters.rules import RulesEngine
from rootcause.adapters.sqlite_events import SqliteEventLog
from rootcause.application.agent import RunResult
from rootcause.application.diff import RunRecord
from rootcause.application.evals import SuiteReport, grade
from rootcause.application.rca_benchmarks import openrca_score, rcaeval_service_hit
from rootcause.application.stats import cluster_bootstrap
from rootcause.composition import Benchmark, external_case_ids, investigate, run_cases
from rootcause.domain.answers import Diagnosis, Outcome
from rootcause.domain.scenario import Case, Category
from rootcause.domain.telemetry import MetricPoint, Span
from rootcause.interfaces.cli import app

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"
OPENRCA = FIXTURES / "openrca"
BANK = OPENRCA / "Bank"
RCAEVAL = FIXTURES / "rcaeval"
RCAEVAL_CASE = RCAEVAL / "RE2-OB" / "checkoutservice_cpu" / "1"

ALL_THREE = (
    "The only root cause occurrence time is within 1 minutes (i.e., <=1min) of "
    "2021-03-04 01:27:00\n"
    "The only predicted root cause component is Tomcat01\n"
    "The only predicted root cause reason is high CPU usage\n"
)
TWO_FAILURES = (
    "The 1-th predicted root cause component is node-1\n"
    "The 1-th predicted root cause reason is node CPU load\n"
    "The 2-th predicted root cause component is adservice-0\n"
    "The 2-th predicted root cause reason is container memory load\n"
)


def _json(*failures: dict[str, str]) -> str:
    return json.dumps({str(i): f for i, f in enumerate(failures, start=1)})


@pytest.mark.parametrize(
    ("prediction", "points", "score"),
    [
        (
            _json({"root cause occurrence datetime": "2021-03-04 01:27:45",
                   "root cause component": "Tomcat01", "root cause reason": "high CPU usage"}),
            ALL_THREE, 1.0,
        ),
        # 61 seconds off: the time misses, the other two count
        (
            _json({"root cause occurrence datetime": "2021-03-04 01:28:01",
                   "root cause component": "Tomcat01", "root cause reason": "high CPU usage"}),
            ALL_THREE, 0.67,
        ),
        (_json({"root cause component": "Tomcat01"}), ALL_THREE, 0.33),
        # names compare exactly
        (_json({"root cause component": "tomcat01"}), ALL_THREE, 0.0),
        # two predicted failures for a one-failure query score 0, whatever they say
        (
            _json({"root cause component": "Tomcat01"}, {"root cause component": "Tomcat02"}),
            ALL_THREE, 0.0,
        ),
        # failures are matched in the best order
        (
            _json({"root cause component": "adservice-0",
                   "root cause reason": "container memory load"},
                  {"root cause component": "node-1", "root cause reason": "node CPU load"}),
            TWO_FAILURES, 1.0,
        ),
        ("Tomcat01 had high CPU usage.", ALL_THREE, 0.0),
    ],
)  # fmt: skip
def test_openrca_score_follows_upstream_evaluate(prediction: str, points: str, score: float):
    assert openrca_score(prediction, points) == score


def test_rcaeval_folds_the_prediction_to_its_service():
    assert rcaeval_service_hit(" CheckoutService_cpu ", "checkoutservice")
    assert rcaeval_service_hit("redis-db", "redis")
    assert not rcaeval_service_hit("frontend", "checkoutservice")


def test_openrca_case_loads_its_window_and_no_more():
    case = load_openrca_case(BANK, 0)
    store = case.store
    app_rr = store.query_metrics("ServiceTest1", "rr")
    assert [p.value for p in app_rr[0].points] == [100.0, 61.0]  # the 00:04 row is outside
    assert store.query_metrics("Tomcat04") == []
    assert [log.level for log in store.logs] == ["error"]
    roots = store.search_traces("IG01")
    assert [s.span_id for s in roots] == ["21030300016145905760"]
    assert len(store.get_trace(roots[0].trace_id)) == 2
    assert case.scenario.alert.service == "Bank"


def test_openrca_reads_telecom_columns():
    store = load_openrca_case(OPENRCA / "Telecom", 0).store
    assert len(store.query_metrics("docker_008", "container_mem_used")[0].points) == 2
    spans = {s.service: s for s in store.spans}
    assert spans["os_021"].parent_id is None and spans["os_021"].status == "ok"
    assert spans["docker_006"].status == "error"


def test_openrca_reads_market_columns():
    case = load_openrca_case(OPENRCA / "Market" / "cloudbed-1", 0)
    store = case.store
    assert len(store.query_metrics("node-6.adservice2-0")[0].points) == 2
    [root] = store.search_traces("frontend-0")
    assert root.name == "hipstershop.CheckoutService/PlaceOrder" and root.status == "ok"
    assert [s.status for s in store.get_trace(root.trace_id)] == ["ok", "error"]
    assert [log.level for log in store.logs] == ["warn"]
    text = case.scenario.alert.render()
    assert "node CPU spike" in text and "recommendationservice2-0" in text  # Market's lists


def test_rescoring_upstream_prediction_files_orders_by_row_id():
    assert rescore_openrca(OPENRCA / "agent-Bank.csv", BANK / "query.csv") == [0.67, 1.0]
    with pytest.raises(ValueError, match="rows"):
        rescore_openrca(OPENRCA / "agent-Bank.csv", OPENRCA / "Telecom" / "query.csv")


async def test_a_case_that_fails_to_load_is_a_harness_error_not_a_crash():
    def broken() -> Case:
        raise ValueError("query.csv and record.csv disagree")

    loaders = [("bad", broken), ("good", lambda: load_rcaeval_case(RCAEVAL_CASE))]
    report = await run_cases(
        loaders, HeuristicProvider, events=SqliteEventLog(), budget_usd=1.0, isolate=True
    )
    assert [g.status for g in report.grades] == ["error", "scored"]
    assert "disagree" in report.grades[0].note
    with pytest.raises(ValueError):
        await run_cases(loaders, HeuristicProvider, events=SqliteEventLog(), budget_usd=1.0)


def test_openrca_alert_carries_the_question_but_no_label():
    case = load_openrca_case(BANK, 0)
    text = case.scenario.alert.render()
    assert "between 01:00 and 01:30" in text
    assert "high JVM CPU load" in text and "Redis02" in text  # the published candidate lists
    assert "01:27" not in text and "1614792420" not in text
    truth = case.scenario.truth
    assert truth is not None and truth.grading == "openrca" and truth.scoring_points
    assert case.scenario.id == "openrca-bank-000"


def test_openrca_refuses_misaligned_files(tmp_path: Path):
    for name in ("query.csv", "record.csv"):
        (tmp_path / name).write_text((BANK / name).read_text())
    rows = (BANK / "record.csv").read_text().splitlines()
    (tmp_path / "record.csv").write_text("\n".join([rows[0], rows[2], rows[1]]) + "\n")
    with pytest.raises(ValueError, match="disagree"):
        load_openrca_case(tmp_path, 0)


def test_rcaeval_case_loads_and_hides_the_answer_bearing_path():
    case = load_rcaeval_case(RCAEVAL_CASE)
    store = case.store
    assert {m.service for m in store.metrics} == {"frontend", "checkoutservice", "redis"}
    assert not [m for m in store.metrics if m.name.endswith("_latency-50")]
    assert len(store.query_metrics("checkoutservice", "checkoutservice_cpu")[0].points) == 3
    assert [log.service for log in store.query_logs(level="error")] == ["checkoutservice"]
    root = store.search_traces("frontend")[0]
    assert root.duration_ms == 950.0 and root.status == "error"
    assert root.service == "frontend"  # the trace file says frontendservice
    assert case.scenario.alert.service == "frontend"
    # Every case has a checkoutservice_cpu series; the directory name is what must not show.
    visible = [case.scenario.alert.render(), *store.evidence_ids()]
    assert not [v for v in visible if "checkoutservice_cpu/" in v or "RE2-OB/" in v]
    assert "checkout" not in case.scenario.id + case.scenario.title
    truth = case.scenario.truth
    assert truth is not None and truth.service == "checkoutservice"


def _result(answer: Diagnosis | None) -> RunResult[Diagnosis]:
    return RunResult[Diagnosis](
        run_id="r", agent="a", outcome=Outcome.ANSWERED if answer else Outcome.NO_ANSWER,
        answer=answer, steps=1, tool_calls=[], cost_usd=0.0, wall_ms=0.0,
    )  # fmt: skip


def _diagnosis(service: str, summary: str = "s", evidence: str = "invented") -> Diagnosis:
    return Diagnosis(
        category=Category.RESOURCE_EXHAUSTION, service=service, summary=summary,
        evidence=[evidence], recommended_action="a", confidence=0.5,
    )  # fmt: skip


def test_openrca_grade_is_the_upstream_score_alone():
    case = load_openrca_case(BANK, 0)
    answer = _json({"root cause occurrence datetime": "2021-03-04 01:27:00",
                    "root cause component": "Tomcat01",
                    "root cause reason": "high CPU usage"})  # fmt: skip
    # Upstream checks no evidence and no tool calls, so neither gates the benchmark pass.
    g = grade(case, _result(_diagnosis("whatever", answer)), provider="p", mode="single",
              tool_calls=0)  # fmt: skip
    assert g.passed and g.score == 1.0 and g.invented_evidence == ["invented"]
    assert g.passes(strict_service=True)  # the benchmark grade never checks the service
    partial = grade(case, _result(_diagnosis("x", _json({"root cause component": "Tomcat01"}))),
                    provider="p", mode="single", tool_calls=1)  # fmt: skip
    assert not partial.passed and partial.score == 0.33
    none = grade(case, _result(None), provider="p", mode="single", tool_calls=1)
    assert none.score == 0.0 and not none.passed


def test_rcaeval_grade_is_service_ac_at_1():
    case = load_rcaeval_case(RCAEVAL_CASE)
    hit = grade(case, _result(_diagnosis("checkoutservice_cpu")), provider="p", mode="single",
                tool_calls=1)  # fmt: skip
    miss = grade(case, _result(_diagnosis("frontend")), provider="p", mode="single", tool_calls=1)
    assert (hit.passed, hit.score, miss.passed, miss.score) == (True, 1.0, False, 0.0)


@pytest.mark.parametrize(
    "load", [lambda: load_openrca_case(BANK, 0), lambda: load_openrca_case(BANK, 1),
             lambda: load_rcaeval_case(RCAEVAL_CASE)],
)  # fmt: skip
async def test_free_providers_end_in_a_scored_miss(load):
    case: Case = load()
    events = SqliteEventLog()
    for engine in (HeuristicProvider(), RulesEngine()):
        run = await investigate(case, engine, events=events, budget_usd=1.0)
        assert run.grade.status == "scored" and not run.grade.passed
        assert run.grade.score == 0.0


def test_case_selection():
    ids, loaders = external_case_ids(Benchmark.OPENRCA, OPENRCA)
    assert ids == [
        "openrca-bank-000", "openrca-bank-001", "openrca-cloudbed-1-000", "openrca-telecom-000"
    ]  # fmt: skip
    assert set(loaders) == set(ids)
    picked, _ = external_case_ids(Benchmark.OPENRCA, OPENRCA, sample=2, seed=7)
    assert picked == external_case_ids(Benchmark.OPENRCA, OPENRCA, sample=2, seed=7)[0]
    assert len(picked) == 2 and set(picked) < set(ids)
    assert list(rcaeval_cases(RCAEVAL)) == [load_rcaeval_case(RCAEVAL_CASE).scenario.id]
    assert list(openrca_cases(BANK)) == ids[:2]
    with pytest.raises(ValueError, match="unknown case"):
        external_case_ids(Benchmark.OPENRCA, OPENRCA, cases=["openrca-bank-999"])


def test_cli_runs_a_benchmark_from_a_data_path(tmp_path: Path):
    runner = CliRunner(env={"NO_COLOR": "1", "COLUMNS": "200"})
    runs = tmp_path / "runs.jsonl"
    out = runner.invoke(
        app,
        ["eval-external", "rcaeval", str(RCAEVAL), "--provider", "heuristic",
         "--runlog", str(tmp_path / "r.sqlite"), "--runs-out", str(runs)],
    )  # fmt: skip
    assert out.exit_code == 0, out.output
    assert "Benchmark score over all 1 case(s)" in out.output
    [row] = [RunRecord.model_validate_json(line) for line in runs.read_text().splitlines()]
    assert row.case.startswith("rcaeval-re2-ob-") and not row.passed
    listed = runner.invoke(app, ["eval-external", "openrca", str(OPENRCA), "--list",
                                 "--case", "openrca-telecom-000"])  # fmt: skip
    assert listed.exit_code == 0 and listed.output.split() == ["openrca-telecom-000"]


def test_dense_metrics_are_thinned_to_a_bounded_series():
    points = [
        MetricPoint(ts=datetime(2024, 1, 16, tzinfo=UTC) + timedelta(seconds=i), value=i)
        for i in range(1200)
    ]  # RE2 samples once a second over the 20-minute window
    thin = _thin(points)
    assert len(thin) == MAX_POINTS
    assert thin[0].ts == points[0].ts and thin[0].value == 4.5  # mean of 0..9


def test_rescore_reports_partial_as_the_share_strictly_between_zero_and_one():
    # Upstream's leaderboard: 58 of 335 archived RCA-Agent answers score in (0, 1) = 17.31%.
    args = ["openrca-rescore", "-p", str(OPENRCA / "agent-Bank.csv"), "-q", str(BANK / "query.csv")]
    out = CliRunner().invoke(app, args).output
    assert "correct 1 (50.00%), partial 1 (50.00%), mean score 83.50%" in out


def test_openrca_span_with_a_parent_outside_the_data_is_a_root():
    # Bank (G4): the gateway span's parent_id is an id that is no span in the files.
    spans = [
        Span(
            span_id="a",
            trace_id="t",
            parent_id="gw-outside@1",
            service="x",
            name="n",
            start=datetime(2021, 3, 4, tzinfo=UTC),
            duration_ms=1.0,
            status="ok",
        ),
        Span(
            span_id="b",
            trace_id="t",
            parent_id="a",
            service="x",
            name="n",
            start=datetime(2021, 3, 4, tzinfo=UTC),
            duration_ms=1.0,
            status="ok",
        ),
    ]
    assert [s.parent_id for s in _roots_from_orphans(spans)] == [None, "a"]


def test_a_service_with_many_series_shares_a_point_budget():
    # Bank (pilot): hundreds of series per service overran the context.
    bank = load_openrca_case(BANK, 0).store
    per_service: dict[str, int] = {}
    for m in bank.metrics:
        per_service[m.service] = per_service.get(m.service, 0) + len(m.points)
    assert max(per_service.values()) <= 1500 + 12 * len(bank.metrics)
    points = [
        MetricPoint(ts=datetime(2021, 3, 4, tzinfo=UTC) + timedelta(seconds=i), value=i)
        for i in range(600)
    ]
    assert len(_thin(points, 30)) == 30


@pytest.mark.parametrize("arm", ["sonnet", "opus", "haiku", "fable", "heuristic", "rules"])
def test_the_re2tt_results_page_quotes_the_committed_rows(arm: str):
    """docs/external-rca-results.md is written from results/external: a rate, interval, count
    or cost there that the rows do not give fails here, as does a pass that is not AC@1."""
    rows = ROOT / "results" / "external" / f"rcaeval-re2tt-{arm}"
    grades = SuiteReport.model_validate_json(rows.with_suffix(".json").read_text()).grades
    runs = [
        RunRecord.model_validate_json(line)
        for line in rows.with_suffix(".jsonl").read_text().splitlines()
    ]
    assert [(g.scenario_id, g.passed, g.cost_usd) for g in grades] == [
        (r.case, r.passed, r.cost) for r in runs
    ]
    assert len({g.scenario_id for g in grades}) == 90
    errors = sum(g.status == "error" for g in grades)
    assert errors == (1 if arm == "fable" else 0)
    assert all(g.passed == g.service_exact == (g.score == 1.0) for g in grades)

    right = sum(g.passed for g in grades)
    broke = sum(g.outcome is Outcome.BUDGET_EXCEEDED for g in grades)
    cost = sum(g.cost_usd for g in grades)
    lo, hi = cluster_bootstrap([[g.passed] for g in grades])
    rate = f"{right / 90:.1%} ({lo:.1%} to {hi:.1%})"
    solved = f"${cost / right:.2f}" if right else "n/a"
    page = (ROOT / "docs" / "external-rca-results.md").read_text()
    counts = f"{right} | {90 - right - broke - errors} | {broke} | {errors}"
    assert f"| {rate} | {counts} | ${cost / 90:.2f} | {solved} |" in page
    if arm == "sonnet":
        assert hi < 0.66 and rate in (ROOT / "README.md").read_text()


@pytest.mark.parametrize("arm", ["sonnet", "haiku", "fable", "heuristic", "rules"])
def test_the_openrca_results_page_quotes_the_committed_rows(arm: str):
    external = ROOT / "results" / "external"
    rows = external / f"openrca-{arm}"
    grades = SuiteReport.model_validate_json(rows.with_suffix(".json").read_text()).grades
    runs = [
        RunRecord.model_validate_json(line)
        for line in rows.with_suffix(".jsonl").read_text().splitlines()
    ]
    assert [(g.scenario_id, g.passed, g.cost_usd) for g in grades] == [
        (r.case, r.passed, r.cost) for r in runs
    ]
    ids = [g.scenario_id for g in grades]
    sample = (external / "openrca-sample.txt").read_text().split()
    assert len(set(ids)) == len(ids) == 335 if arm in ("heuristic", "rules") else ids == sample
    assert not any(g.status == "error" for g in grades)

    n = len(grades)
    scores = [g.score or 0.0 for g in grades]
    right = sum(g.passed for g in grades)
    partial = sum(0.0 < s < 1.0 for s in scores)
    broke = sum(g.outcome is Outcome.BUDGET_EXCEEDED for g in grades)
    cost = sum(g.cost_usd for g in grades)
    lo, hi = cluster_bootstrap([[g.passed] for g in grades])
    rate = f"{right / n:.1%} ({lo:.1%} to {hi:.1%})"
    solved = f"${cost / right:.2f}" if right else "n/a"
    counts = f"{right} | {partial} | {n - right - partial - broke} | {broke}"
    page = (ROOT / "docs" / "external-rca-results.md").read_text()
    row = f"| {rate} | {counts} | {sum(scores) / n:.1%} | ${cost / n:.2f} | {solved} |"
    assert row in page
    if arm == "sonnet":
        assert lo < 0.1134 < hi and rate in (ROOT / "README.md").read_text()
