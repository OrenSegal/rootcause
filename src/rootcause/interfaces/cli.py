"""Command line entry points. Built for CI: JSON on request, meaningful exit codes."""

import asyncio
import json
import os
import textwrap
from datetime import UTC, datetime, timedelta
from importlib import metadata
from pathlib import Path
from typing import Annotated

import typer

from rootcause.application.agent import RunResult
from rootcause.application.brief_loop import failures_markdown
from rootcause.application.conformal import calibration_markdown, reading_markdown
from rootcause.application.diff import RunRecord, diff_markdown, restrict
from rootcause.application.diff import compare as compare_results
from rootcause.application.evals import comparison_markdown
from rootcause.application.lints import lint_markdown
from rootcause.application.loop import Proposal
from rootcause.application.monitor import report_markdown as monitor_markdown
from rootcause.application.triage import (
    ALL_ANSWER,
    STATES,
    failed_jobs,
    failed_steps,
    fired_rule,
    rule_of,
)
from rootcause.composition import (
    CORPUS,
    DEMO_SWEEP,
    LIVE_SETS,
    NO_TOOLS,
    Benchmark,
    EffortLevel,
    Investigation,
    LoopIncompleteError,
    Mode,
    ProviderName,
    QueryKind,
    Retrieval,
    TraceExporter,
    apply_proposal,
    benchmark_runs,
    brief_loop,
    canary_pass,
    check_brief_loop,
    compare,
    configure_tracing,
    conformal_run,
    discover,
    external_case_ids,
    fetch_ci_case,
    freeze_month,
    investigate,
    ladder_replay,
    live_canaries,
    live_rows,
    live_summaries,
    load_brief_loop,
    load_case,
    load_ci_raw,
    load_sweep_spec,
    loop_gate,
    loop_propose,
    monitor_pass,
    monitor_report,
    open_events,
    openai_setup_error,
    plan_sweep,
    provider_factory,
    read_results,
    replay_recorded,
    rescore_openrca,
    resume_investigation,
    retrieval_eval,
    run_cases,
    run_suite,
    run_sweep,
    sweep_answers,
    telemetry_http_app,
    telemetry_server,
    triage_ci,
    write_sweep_report,
)
from rootcause.domain.answers import Diagnosis, Outcome
from rootcause.domain.scenario import Case, TruthClass, category_class
from rootcause.domain.telemetry import FileDiff

app = typer.Typer(no_args_is_help=True, add_completion=False)
monitor_app = typer.Typer(
    no_args_is_help=True,
    help="Online evals: triage live CI failures, label them once the branch goes green, and "
    "alert when precision drops.",
)
app.add_typer(monitor_app, name="monitor")
MONITOR_ALERT = 1
loop_app = typer.Typer(
    no_args_is_help=True,
    help="Loops that change the agent and may only keep what a test supports. propose, gate and "
    "apply: a rule state from live evidence (docs/loop.md), free. failures: what a finished "
    "sweep got wrong, free. brief: one-line edits to the brief (docs/brief-loop.md), calls "
    "models.",
)
app.add_typer(loop_app, name="loop")
GATE_EXIT = {"better": 0, "holds": 0, "regression": 1, "insufficient": 2, "unchanged": 3}


@app.callback()
def main(
    trace: Annotated[
        TraceExporter,
        typer.Option(help="Trace agent runs with OpenTelemetry (needs the otel extra)."),
    ] = TraceExporter.NONE,
) -> None:
    """Incident and CI root-cause agent with known-answer evals."""
    configure_tracing(trace)


EXIT_CODES: dict[Outcome, int] = {
    Outcome.ANSWERED: 0,
    Outcome.ERROR: 1,
    Outcome.NO_ANSWER: 2,
    Outcome.STEP_LIMIT: 2,
    Outcome.BUDGET_EXCEEDED: 3,
    Outcome.REFUSED: 4,
}
EVAL_BELOW_THRESHOLD = 1
DIFF_REGRESSION = 1


def _require_scenarios(root: Path) -> None:
    """An empty suite would print a 0% table and exit 0, which reads as a broken tool."""
    if not discover(root):
        raise typer.BadParameter(
            f"no scenarios in {root.resolve()}. Run from a clone of the repo, or pass a "
            "directory of scenario directories.",
            param_hint="SCENARIOS",
        )


Provider = Annotated[
    ProviderName,
    typer.Option(help="heuristic needs no API key; claude-code uses the Claude Code sign-in."),
]
Model = Annotated[
    str,
    typer.Option(help="Model id for anthropic and claude-code; for openai-compat, required."),
]
Effort = Annotated[
    EffortLevel, typer.Option(help="Reasoning effort for anthropic and claude-code.")
]
BudgetUsd = Annotated[float, typer.Option(help="Hard cap in USD per investigation.")]
EventsPath = Annotated[Path, typer.Option("--runlog", help="SQLite event log path.")]
ScenariosDir = Annotated[Path, typer.Argument(help="Directory of scenario directories.")]
RetrievalOpt = Annotated[
    Retrieval,
    typer.Option(help="Postmortem search for the investigator. Dense modes need the rag extra."),
]
CorpusOpt = Annotated[Path, typer.Option(help="Postmortem corpus directory.")]
ModeOpt = Annotated[Mode, typer.Option(help="single agent, or multi (orchestrator plus workers).")]

DEFAULT_RUNLOG = Path(".rootcause/runs.sqlite")
StrictService = Annotated[
    bool,
    typer.Option(
        "--strict-service",
        help="Count only the one service the truth names, as results before 2026-11-05 did.",
    ),
]


@app.command("investigate")
def investigate_cmd(
    scenario: Annotated[Path, typer.Argument(help="Scenario directory.")],
    provider: Provider = ProviderName.HEURISTIC,
    model: Model = "claude-opus-5-5",
    effort: Effort = EffortLevel.HIGH,
    budget_usd: BudgetUsd = 1.0,
    approve: Annotated[
        bool | None, typer.Option("--approve/--deny", help="Override the scenario's operator.")
    ] = None,
    ask: Annotated[
        bool, typer.Option("--ask", help="You approve or deny each rollback at the terminal.")
    ] = False,
    mode: ModeOpt = Mode.SINGLE,
    runlog: EventsPath = DEFAULT_RUNLOG,
    json_out: Annotated[bool, typer.Option("--json", help="Print the result as JSON.")] = False,
) -> None:
    """Investigate one scenario. Exit codes: 0 answered, 1 error, 2 no answer or step
    limit, 3 budget exceeded, 4 refused."""
    run = asyncio.run(
        investigate(
            load_case(scenario),
            provider_factory(provider, model, effort)(),
            events=open_events(runlog),
            budget_usd=budget_usd,
            mode=mode,
            approve=approve,
            ask=ask,
        )
    )
    _report(run, json_out)


def _report(run: Investigation, json_out: bool) -> None:
    result, graded = run.result, run.grade
    if json_out:
        typer.echo(run.model_dump_json(indent=2))
    else:
        typer.echo(f"run {result.run_id}: {result.outcome} in {result.steps} step(s)")
        typer.echo(f"  cost ${result.cost_usd:.4f}, {result.wall_ms:.0f} ms")
        if result.note:
            typer.echo(f"  note: {result.note}")
        if d := result.answer:
            typer.echo(f"  {d.category} in {d.service} (confidence {d.confidence:.2f})")
            typer.echo(f"  {d.summary}")
            typer.echo(f"  evidence: {', '.join(d.evidence)}")
            typer.echo(f"  action: {d.recommended_action}")
        typer.echo(f"  grade: {'pass' if graded.passed else 'fail'}")
    raise typer.Exit(EXIT_CODES[result.outcome])


@app.command("resume")
def resume_cmd(
    run_id: Annotated[str, typer.Argument(help="Run id from `investigate` or the run log.")],
    scenarios: Annotated[Path, typer.Option(help="Directory of scenarios.")] = Path("scenarios"),
    provider: Provider = ProviderName.HEURISTIC,
    model: Model = "claude-opus-5-5",
    effort: Effort = EffortLevel.HIGH,
    budget_usd: BudgetUsd = 1.0,
    approve: Annotated[
        bool | None, typer.Option("--approve/--deny", help="Override the scenario's operator.")
    ] = None,
    retrieval: RetrievalOpt = Retrieval.NONE,
    runlog: EventsPath = DEFAULT_RUNLOG,
    json_out: Annotated[bool, typer.Option("--json", help="Print the result as JSON.")] = False,
) -> None:
    """Finish a crashed single-agent run from its log. Tool calls whose results were logged
    are not run again; a side-effecting call with no logged result is reported to the model as
    outcome unknown. Pass the same --retrieval and --approve/--deny as the original run: the
    log does not record them. Same exit codes as investigate."""
    if not runlog.exists():
        raise typer.BadParameter(f"no run log at {runlog}", param_hint="--runlog")
    try:
        run = asyncio.run(
            resume_investigation(
                open_events(runlog),
                run_id,
                scenarios,
                provider_factory(provider, model, effort)(),
                budget_usd=budget_usd,
                approve=approve,
                retrieval=retrieval,
            )
        )
    except (KeyError, ValueError) as e:
        raise typer.BadParameter(str(e)) from e
    _report(run, json_out)


DEMO = Path(__file__).resolve().parent.parent / "demo"
DEMO_CASES = (
    ("005-inventory-bad-deploy", ProviderName.HEURISTIC, "an incident: errors after a deploy"),
    ("ci-dask-43458367591", ProviderName.RULES, "a real CI failure in dask/dask"),
    ("ci-beets-39011669390", ProviderName.RULES, "a real CI failure in beetbox/beets"),
    ("ci-ipykernel-40696432425", ProviderName.RULES, "a real CI failure in ipython/ipykernel"),
)


def _show(result: RunResult[Diagnosis], by: str) -> None:
    if d := result.answer:
        typer.echo(f"  {by}: {d.category} in {d.service}")
        typer.echo(f"  {textwrap.shorten(d.summary, 240, placeholder=' ...')}")
        typer.echo(f"  evidence: {', '.join(d.evidence)}")
    else:
        typer.echo(f"  {by}: no answer ({result.outcome})")
        if result.note:
            typer.echo(f"  {result.note}")


@app.command("demo")
def demo_cmd() -> None:
    """Run four bundled cases with known answers. No API key, no network, no clone. The
    CI cases run the free rules as set; where they abstain, the demo replays the answer the
    ladder gave in the committed sweep and grades it."""
    recorded = json.loads((DEMO / "recorded.json").read_text())
    passed = 0
    for name, provider, what in DEMO_CASES:
        case = load_case(DEMO / name)
        run = asyncio.run(
            investigate(
                case,
                provider_factory(provider, "none", EffortLevel.HIGH)(),
                events=open_events(),
                budget_usd=1.0,
            )
        )
        typer.echo(f"{name}: {what}")
        _show(run.result, provider)
        graded = run.grade
        if run.result.answer is None and name in recorded:
            r = replay_recorded(case, recorded[name])
            _show(r.result, f"ladder, recorded {r.config} run (rep {r.rep}, no model called)")
            graded = r.grade
        ok = graded.passes()
        passed += ok
        typer.echo(f"  grade against the known answer: {'pass' if ok else 'fail'}")
    typer.echo(
        f"\n{passed} of {len(DEMO_CASES)} graded pass. They show the paths, not the accuracy: "
        "dask and beets were picked in an earlier version so the rules passed, and ipykernel "
        "was drawn from the 117 held-out cases with seed 20261209 before its answer was read. "
        "The rules abstain until they pass a stop rule (docs/rules-stop-rule-prereg.md), so "
        f"the ladder's recorded answer (repeat 0 of {DEMO_SWEEP}) is graded instead, pass or "
        "fail. On all 117 held-out cases that ladder scores 94.9% balanced accuracy.\n"
        "Next: rootcause ci-triage --repo OWNER/NAME --run RUN_ID (needs the gh CLI)."
    )


@app.command("eval")
def eval_cmd(
    scenarios: ScenariosDir = Path("scenarios"),
    provider: Provider = ProviderName.HEURISTIC,
    model: Model = "claude-opus-5-5",
    effort: Effort = EffortLevel.HIGH,
    budget_usd: BudgetUsd = 1.0,
    min_pass_rate: Annotated[float, typer.Option(help="Fail below this pass rate.")] = 1.0,
    mode: ModeOpt = Mode.SINGLE,
    runlog: EventsPath = DEFAULT_RUNLOG,
    json_path: Annotated[Path | None, typer.Option("--json-out", help="Write JSON.")] = None,
    summary_md: Annotated[
        Path | None, typer.Option(help="Append a markdown table (default $GITHUB_STEP_SUMMARY).")
    ] = None,
    strict_service: StrictService = False,
) -> None:
    """Run every scenario, grade it, and exit 1 below --min-pass-rate."""
    _require_scenarios(scenarios)
    report = asyncio.run(
        run_suite(
            scenarios,
            provider_factory(provider, model, effort),
            events=open_events(runlog),
            budget_usd=budget_usd,
            mode=mode,
            strict_service=strict_service,
        )
    )
    md = report.markdown()
    typer.echo(md)
    if json_path:
        json_path.write_text(report.model_dump_json(indent=2))
    target = summary_md or (Path(p) if (p := os.environ.get("GITHUB_STEP_SUMMARY")) else None)
    if target:
        with target.open("a") as f:
            f.write(md)
    raise typer.Exit(0 if report.pass_rate >= min_pass_rate else EVAL_BELOW_THRESHOLD)


@app.command("eval-external")
def eval_external_cmd(
    benchmark: Annotated[Benchmark, typer.Argument(help="Which public benchmark.")],
    data: Annotated[
        Path,
        typer.Argument(
            help="Downloaded data: an OpenRCA system directory (holding query.csv) or a tree "
            "of them; an RCAEval dataset directory such as RE2/RE2-TT, or a tree of them."
        ),
    ],
    provider: Provider = ProviderName.HEURISTIC,
    model: Model = "claude-opus-5-5",
    effort: Effort = EffortLevel.HIGH,
    budget_usd: BudgetUsd = 1.0,
    case: Annotated[list[str] | None, typer.Option(help="Run only this case id. Repeat.")] = None,
    sample: Annotated[
        int | None, typer.Option(help="Run this many cases, drawn by --seed.")
    ] = None,
    seed: Annotated[int, typer.Option(help="Seed for --sample.")] = 0,
    list_only: Annotated[
        bool, typer.Option("--list", help="Print the selected case ids and stop.")
    ] = False,
    runlog: EventsPath = DEFAULT_RUNLOG,
    json_path: Annotated[Path | None, typer.Option("--json-out", help="Write JSON.")] = None,
    runs_out: Annotated[
        Path | None, typer.Option(help="Write one JSONL row per case, for `rootcause diff`.")
    ] = None,
) -> None:
    """Run a public root-cause benchmark from its data on disk and grade it with the
    benchmark's own scoring (docs/external-rca-benchmarks.md)."""
    try:
        ids, loaders = external_case_ids(benchmark, data, cases=case, sample=sample, seed=seed)
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e
    if list_only:
        typer.echo("\n".join(ids))
        return
    report = asyncio.run(
        run_cases(
            [(i, loaders[i]) for i in ids],
            provider_factory(provider, model, effort),
            events=open_events(runlog),
            budget_usd=budget_usd,
            isolate=True,
        )
    )
    typer.echo(report.markdown())
    if json_path:
        json_path.write_text(report.model_dump_json(indent=2))
    if runs_out:
        rows = [
            RunRecord(
                case=g.scenario_id, passed=g.passed, cost=g.cost_usd, error=g.status == "error"
            )
            for g in report.grades
        ]
        runs_out.write_text("".join(r.model_dump_json() + "\n" for r in rows))


@app.command("openrca-rescore")
def openrca_rescore_cmd(
    predictions: Annotated[
        list[Path], typer.Option("-p", help="Predictions CSV (a `prediction` column). Repeat.")
    ],
    queries: Annotated[list[Path], typer.Option("-q", help="Its query.csv, in the same order.")],
) -> None:
    """Score OpenRCA prediction files with the ported scorer, as upstream's
    `python -m main.evaluate -p ... -q ...` does: the check that the port is exact."""
    if len(predictions) != len(queries):
        raise typer.BadParameter("give one -q per -p")
    scores = [s for p, q in zip(predictions, queries, strict=True) for s in rescore_openrca(p, q)]
    correct = sum(s == 1.0 for s in scores)
    partial = sum(0.0 < s < 1.0 for s in scores)
    typer.echo(
        f"{len(scores)} queries: correct {correct} ({correct / len(scores):.2%}), "
        f"partial {partial} ({partial / len(scores):.2%}), "
        f"mean score {sum(scores) / len(scores):.2%}"
    )


@app.command("compare")
def compare_cmd(
    scenarios: ScenariosDir = Path("scenarios"),
    provider: Annotated[
        list[ProviderName] | None, typer.Option(help="Repeat for several. Default: heuristic.")
    ] = None,
    mode: Annotated[
        list[Mode] | None, typer.Option(help="Repeat for several. Default: both.")
    ] = None,
    model: Model = "claude-opus-5-5",
    effort: Effort = EffortLevel.HIGH,
    budget_usd: BudgetUsd = 1.0,
    runlog: EventsPath = DEFAULT_RUNLOG,
) -> None:
    """Run the same scenarios under each provider and mode and print one table."""
    _require_scenarios(scenarios)
    reports, notes = asyncio.run(
        compare(
            scenarios,
            [provider_factory(p, model, effort) for p in provider or [ProviderName.HEURISTIC]],
            mode or list(Mode),
            events=open_events(runlog),
            budget_usd=budget_usd,
        )
    )
    typer.echo(comparison_markdown(reports, notes))


@app.command("sweep")
def sweep_cmd(
    spec: Annotated[Path, typer.Argument(help="Sweep file (YAML).")],
    out: Annotated[
        Path | None, typer.Option(help="Results directory. Default: results/sweeps/<name>.")
    ] = None,
    concurrency: Annotated[int, typer.Option(help="Investigations in flight at once.")] = 1,
    dry_run: Annotated[bool, typer.Option(help="Print the run count and stop.")] = False,
) -> None:
    """Run every configuration in a sweep file several times. Resumable: runs already
    in the results directory are skipped, and harness errors are retried."""
    loaded = load_sweep_spec(spec)
    target = out or Path("results/sweeps") / loaded.name
    total, done = plan_sweep(loaded, target)
    typer.echo(f"{total} runs planned, {done} done, {total - done} to run")
    if dry_run:
        return
    counts = asyncio.run(run_sweep(loaded, target, concurrency=concurrency))
    crashed = f", {counts['crashed']} crashed (retried next time)" if counts["crashed"] else ""
    typer.echo(f"ran {counts['ran']}, skipped {counts['skipped']}{crashed}; results in {target}")


@app.command("report")
def report_cmd(
    out: Annotated[Path, typer.Argument(help="A sweep results directory.")],
    strict_service: StrictService = False,
) -> None:
    """Summarize a sweep: intervals, pass^k, cost per solved incident, frontier.
    Writes report.md and summary.json next to the rows."""
    typer.echo(write_sweep_report(out, strict_service=strict_service))


@app.command("diff")
def diff_cmd(
    a: Annotated[str, typer.Argument(metavar="A", help="Baseline: a results file or directory.")],
    b: Annotated[str, typer.Argument(metavar="B", help="Candidate, in either form.")],
    intersect: Annotated[
        bool, typer.Option("--intersect", help="Drop cases present on one side only.")
    ] = False,
    fail_on_regression: Annotated[
        bool, typer.Option("--fail-on-regression", help="Exit 1 when A is better than B.")
    ] = False,
    strict_service: StrictService = False,
    class_: Annotated[
        TruthClass | None,
        typer.Option(
            "--class",
            help="Only cases of this truth class (change or not_change). The class comes "
            "from class-graded sweep rows, or a truth_class field in a JSONL file.",
        ),
    ] = None,
    cases: Annotated[
        Path | None,
        typer.Option(help="Only the case ids listed in this file, one per line."),
    ] = None,
    pass_at: Annotated[
        float | None,
        typer.Option(help="Score that counts as a pass, for results graded in fractions."),
    ] = None,
    json_out: Annotated[bool, typer.Option("--json", help="Print the result as JSON.")] = False,
) -> None:
    """Did B beat A, or is the gap noise? Pairs the two result sets by case. A JSONL file
    has one run per line: {"case": str, "passed": bool, "cost": float, "error": bool},
    cost and error optional. Runs marked as errors count toward cost, not the pass rate.
    Also reads SWEEP_DIR:CONFIG, an Inspect AI log (.eval or .json), a Harbor job directory
    and an Every Eval Ever samples file; add :NAME when the results hold several scores."""
    try:
        sides = [
            (s, read_results(s, strict_service=strict_service, pass_at=pass_at)) for s in (a, b)
        ]
        ids = cases.read_text().split() if cases else None
        sides = restrict(sides, truth_class=class_, cases=ids)
        report = compare_results(sides[0], sides[1], intersect=intersect)
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e
    typer.echo(report.model_dump_json(indent=2) if json_out else diff_markdown(report))
    if fail_on_regression and report.verdict == "a_better":
        raise typer.Exit(DIFF_REGRESSION)


@app.command("ladder")
def ladder_cmd(
    sweep_dir: Annotated[Path, typer.Argument(help="A finished sweep results directory.")],
    cheap: Annotated[str, typer.Option(help="Config answering what the rules leave.")],
    strong: Annotated[str, typer.Option(help="Config for answers a lint flags.")],
    out: Annotated[
        Path | None,
        typer.Option(help="Write the ladder's runs here as JSONL, for `rootcause diff`."),
    ] = None,
    all_rules_answer: Annotated[
        bool,
        typer.Option(help="Every rule answers, as in the published rows, whatever STATES says."),
    ] = False,
) -> None:
    """Replay a finished sweep as a triage ladder, with no model calls: the rules
    first (each answering or abstaining as `triage.STATES` says), the cheap config where
    they abstain, the strong config where a lint flags the cheap answer. Reads the sweep
    without writing to it."""
    states = ALL_ANSWER if all_rules_answer else STATES
    try:
        result = asyncio.run(ladder_replay(sweep_dir, cheap, strong, states))
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e
    lines = [result.replay.markdown(), "| rule | answered | passed |", "|---|---|---|"]
    for rule in sorted({r for _, r, _ in result.rules}):
        hits = [ok for _, r, ok in result.rules if r == rule]
        lines.append(f"| {rule} | {len(hits)} | {sum(hits)} |")
    lines += [
        "",
        lint_markdown(result.lints, "Lints on every answer"),
        lint_markdown(result.lints_after_rules, "Lints on answers where the rules abstained"),
    ]
    typer.echo("\n".join(lines))
    if out is not None:
        records = [s.record() for s in result.replay.steps]
        out.write_text("".join(r.model_dump_json(exclude={"error"}) + "\n" for r in records))
        typer.echo(f"wrote {len(records)} runs to {out}")


@app.command("calibrate")
def calibrate_cmd(
    sweep_dir: Annotated[Path, typer.Argument(help="The finished sweep to calibrate on (dev).")],
    cheap: Annotated[str, typer.Option(help="Config answering what the rules leave.")],
    strong: Annotated[str, typer.Option(help="Config for answers that are not certified.")],
    alpha: Annotated[float, typer.Option(help="Certify precision at least 1 - alpha.")] = 0.05,
    delta: Annotated[
        float, typer.Option(help="With probability 1 - delta, over all five components.")
    ] = 0.05,
    evaluate: Annotated[
        Path | None,
        typer.Option(help="A sweep to read the frozen calibration on, and to replay."),
    ] = None,
) -> None:
    """Certify which rules, and which cheap-model confidence, may answer with precision at
    least 1 - alpha (Learn then Test, docs/conformal-prereg.md). Calls no model, writes
    nothing; changes no state: it reports what the calibration would set."""
    try:
        run = asyncio.run(conformal_run(sweep_dir, cheap, strong, alpha, delta, evaluate))
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e
    typer.echo(f"### Calibration on {sweep_dir} (alpha {alpha}, delta {delta})\n")
    typer.echo(calibration_markdown(run.calibrations))
    if evaluate is not None and run.ladder and run.as_set:
        typer.echo(f"### Read on {evaluate}, thresholds frozen\n")
        typer.echo(reading_markdown(run.readings, run.runs, alpha))
        if (e := run.every_unflagged) and e.precision is not None:
            typer.echo(
                f"Cheap answers above the highest calibration confidence ({run.top}): "
                f"{run.above_top} of {e.answered} (deviation D1 bounds the error by this share)."
                f"\nDescriptive, no guarantee: every unflagged cheap answer, {e.correct} of "
                f"{e.answered} correct, {e.precision:.1%} ({e.low:.1%} to {e.high:.1%}).\n"
            )
        typer.echo("#### As calibrated\n\n" + run.ladder.markdown())
        typer.echo("#### As the code runs today (triage.STATES)\n\n" + run.as_set.markdown())


NO_KEY = {ProviderName.RULES, ProviderName.HEURISTIC}
ADD_A_MODEL = (
    "For a model's verdict with your own key, on any OpenAI-compatible API: set "
    "ROOTCAUSE_OPENAI_BASE_URL and ROOTCAUSE_OPENAI_API_KEY, then add "
    "--provider openai-compat --model NAME."
)


@app.command("ci-triage")
def ci_triage_cmd(
    ctx: typer.Context,
    repo: Annotated[str | None, typer.Option(help="owner/name, with --run.")] = None,
    run: Annotated[int | None, typer.Option(help="GitHub Actions run id.")] = None,
    raw: Annotated[Path | None, typer.Option(help="A recorded raw/ directory, offline.")] = None,
    record: Annotated[Path | None, typer.Option(help="Save the run as a scenario here.")] = None,
    provider: Provider = ProviderName.HEURISTIC,
    mode: ModeOpt = Mode.SINGLE,
    model: Model = "claude-opus-5-5",
    effort: Effort = EffortLevel.HIGH,
    budget_usd: BudgetUsd = 1.0,
    runlog: EventsPath = DEFAULT_RUNLOG,
    comment_md: Annotated[
        Path | None, typer.Option(help="Write a PR comment body here. Nothing is posted.")
    ] = None,
    context: Annotated[
        bool | None,
        typer.Option(
            help="Also read the commits' patches and the workflow's earlier runs. Default: "
            "only for a provider that investigates with tools."
        ),
    ] = None,
) -> None:
    """Investigate a failed GitHub Actions run. Read-only: uses `gh` to fetch, never posts."""
    try:
        if raw is not None:
            case = load_ci_raw(raw)
        elif repo and run:
            case = fetch_ci_case(
                repo,
                run,
                record_to=record,
                context=provider not in NO_TOOLS if context is None else context,
            )
        else:
            raise typer.BadParameter("pass --repo and --run, or --raw")
    except ValueError as e:
        typer.echo(f"Cannot triage this run: {e}", err=True)
        raise typer.Exit(1) from e
    if provider is ProviderName.OPENAI_COMPAT:
        # The default model is a Claude id; it must not go to someone else's endpoint.
        # By name: typer vendors click, so click's own enum is a different class.
        source = ctx.get_parameter_source("model")
        given = source is not None and source.name != "DEFAULT"
        if problem := openai_setup_error(given):
            typer.echo(problem, err=True)
            raise typer.Exit(1)
    llm = provider_factory(provider, model, effort, explain=True)()
    result = asyncio.run(
        triage_ci(case, llm, events=open_events(runlog), budget_usd=budget_usd, mode=mode)
    )
    body = ci_comment(
        case, result.answer, provider=llm.name, outcome=result.outcome, note=result.note
    )
    typer.echo(body)
    if comment_md:
        comment_md.write_text(body)
    if result.answer is None and provider in NO_KEY:
        typer.echo(ADD_A_MODEL, err=True)
    raise typer.Exit(EXIT_CODES[result.outcome])


CI_HEADING = "### CI failure triage"
NO_RULE_FIRED = "No rule fired; this needs a person or a model."
RULE_HELD = (
    "Rule {rule} fired but is set to abstain until it proves precise; this needs a person or "
    "a model."
)
MAX_LOG_LINES = 5
MAX_LINE_CHARS = 240


def _plain(text: str) -> str:
    """Text from a log, a commit or a model, made safe for a PR comment: it can't close a
    code span or mention anyone. On a fork's pull request all of it is untrusted."""
    return text.replace("`", "'").replace("@", "@​")


def _version() -> str:
    try:
        return metadata.version("rootcause-agent")
    except metadata.PackageNotFoundError:
        return "dev"


def _what_failed(case: Case) -> str:
    spans = case.store.spans
    failed = failed_jobs(spans)
    if not failed:
        return _plain(case.scenario.alert.summary)
    names = [f"`{_plain(j.name)}`" for j in failed[:3]]
    more = f" and {len(failed) - 3} more" if len(failed) > 3 else ""
    steps = failed_steps(spans, failed[0])
    at = f" at step `{_plain(steps[0])}`" if steps and len(failed) == 1 else ""
    if len(names) == 1:
        return f"Job {names[0]} failed{at}."
    listed = f"{', '.join(names[:-1])} and {names[-1]}" if not more else ", ".join(names)
    return f"Jobs {listed}{more} failed."


def _cited_context(case: Case, d: Diagnosis) -> list[str]:
    """The diffs and earlier runs an answer cites, which no log line shows."""
    known = {x.id: x for x in [*(case.store.diffs or []), *(case.store.history or [])]}
    out = []
    for item in [known[e] for e in d.evidence if e in known][:MAX_LOG_LINES]:
        if isinstance(item, FileDiff):
            out.append(f"- commit `{item.deploy_id}` changes `{_plain(item.path)}`")
        else:
            same = ", with the same failing line" if item.shared_failures else ""
            out.append(
                f"- run {item.id.removeprefix('past-')} on `{_plain(item.branch)}` ended in "
                f"{item.conclusion} before this one{same}"
            )
    return ["", "Also cited:", "", *out] if out else []


def ci_comment(
    case: Case, d: Diagnosis | None, *, provider: str, outcome: Outcome, note: str = ""
) -> str:
    """Two or three plain sentences: what failed, whether the change under test caused
    it and which commit, then the log lines behind it, and a one-line footer."""
    rule = rule_of(d.summary) if d is not None else None
    held = fired_rule(note) if d is None else None
    lines = [CI_HEADING, ""]
    if d is None:
        why = NO_RULE_FIRED if provider == "rules" else f"No diagnosis ({outcome})."
        if provider != "rules" and note and not held:
            # A wrong key or URL, or a reply that could not be used, must show in the job
            # summary, not only in a run log.
            why += f" {_plain(note)[:MAX_LINE_CHARS]}"
        if held:
            why = RULE_HELD.format(rule=held)
        lines.append(f"{_what_failed(case)} {why}")
    else:
        reason = (d.summary.removeprefix(f"rule {rule}: ") if rule else d.summary).strip()
        reason = _plain(reason[:1].upper() + reason[1:]).rstrip(".")
        deploys = {dep.id: dep for dep in case.store.deploys}
        commits = [deploys[e] for e in d.evidence if e in deploys]
        if category_class(d.category) == "change":
            verdict = "The change under test likely caused it"
            if commits:
                c = commits[0]
                verdict += f": commit `{c.id}` ({_plain(c.summary)})"
        else:
            verdict = "The change under test likely did not cause it"
        lines.append(f"{_what_failed(case)} {verdict}. {reason}.")
        logs = {line.id: line for line in case.store.logs}
        cited = [logs[e] for e in d.evidence if e in logs][:MAX_LOG_LINES]
        if cited:
            lines += ["", "The log lines behind it:", "", "```text"]
            lines += [f"{_plain(line.message)[:MAX_LINE_CHARS]}" for line in cited]
            lines.append("```")
        lines += _cited_context(case, d)
    by = f"{provider} provider" + (f", rule {rule}" if rule else "")
    if d is None:
        by += (
            f", rule {held} set to abstain"
            if held
            else ", no rule fired"
            if provider == "rules"
            else ""
        )
    else:
        by += ". Review before acting"
    lines += ["", f"<sub>rootcause {_version()}, {by}.</sub>"]
    return "\n".join(lines) + "\n"


@app.command("mcp")
def mcp_cmd(
    scenarios: Annotated[Path, typer.Option(help="Directory of scenarios.")] = Path("scenarios"),
    provider: Provider = ProviderName.HEURISTIC,
    model: Model = "claude-opus-5-5",
    effort: Effort = EffortLevel.HIGH,
    budget_usd: BudgetUsd = 1.0,
    runlog: EventsPath = DEFAULT_RUNLOG,
) -> None:
    """Serve rootcause to coding agents over MCP (stdio)."""
    from rootcause.interfaces.mcp_server import build_agent_server

    build_agent_server(
        scenarios.resolve(),
        provider_factory(provider, model, effort),
        open_events(runlog),
        budget_usd,
    ).run()


@app.command("telemetry-mcp")
def telemetry_mcp_cmd(
    scenario: Annotated[Path, typer.Argument(help="Scenario directory.")],
    retrieval: RetrievalOpt = Retrieval.NONE,
    corpus: CorpusOpt = CORPUS,
    allow_rollback: Annotated[
        bool, typer.Option(help="Also serve rollback_deploy. Only your MCP client can gate it.")
    ] = False,
) -> None:
    """Serve one scenario's raw telemetry tools over MCP (stdio), so any agent,
    Claude Code included, can investigate it directly. Read-only unless --allow-rollback:
    no operator or approval policy runs on this path."""
    telemetry_server(scenario, retrieval, corpus, rollback=allow_rollback).run()


@app.command("telemetry-http")
def telemetry_http_cmd(
    scenarios: Annotated[Path, typer.Option(help="Directory of scenarios.")] = Path("scenarios"),
    host: Annotated[
        str, typer.Option(help="Bind address; 0.0.0.0 only behind a trusted proxy.")
    ] = "127.0.0.1",
    port: int = 8000,
) -> None:
    """Serve every scenario's read-only telemetry tools over streamable HTTP, for a public
    deployment: /scenarios/<dir>/mcp per scenario and /healthz. Never serves rollback."""
    import uvicorn

    uvicorn.run(telemetry_http_app(scenarios.resolve()), host=host, port=port)


@app.command("web")
def web_cmd(host: str = "127.0.0.1", port: int = 8000) -> None:
    """Serve the paste-a-failed-run page. Reads public repositories through `gh`; with
    ANTHROPIC_API_KEY set, a small model answers what the rules leave, under a daily cap."""
    import uvicorn

    from rootcause.composition import web_settings
    from rootcause.interfaces.web import web_app

    uvicorn.run(web_app(web_settings()), host=host, port=port)


@app.command("retrieval-eval")
def retrieval_eval_cmd(
    retrieval: Annotated[
        list[Retrieval] | None, typer.Option(help="Repeat for several. Default: bm25.")
    ] = None,
    scenarios: ScenariosDir = Path("scenarios"),
    corpus: CorpusOpt = CORPUS,
    query: Annotated[
        QueryKind, typer.Option(help="alert, or alert plus the first error log line.")
    ] = "alert",
    min_recall_at_5: Annotated[
        float | None,
        typer.Option(min=0.0, max=1.0, help="Exit 1 when any retriever's recall@5 is below this."),
    ] = None,
) -> None:
    """Score postmortem search on its own: recall@k, MRR and nDCG@5 against the labels
    in corpus/qrels.yaml, with index time and per-query latency."""
    below: list[str] = []
    lines = [
        "| retriever | queries | recall@1 | recall@3 | recall@5 | MRR | nDCG@5 "
        "| index | p50 / p90 query | misses at 5 |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for mode in retrieval or [Retrieval.BM25]:
        r = retrieval_eval(mode, scenarios, corpus, query)
        lines.append(
            f"| {r.retriever} | {r.queries} | {r.recall_at_1:.2f} | {r.recall_at_3:.2f} "
            f"| {r.recall_at_5:.2f} | {r.mrr:.2f} | {r.ndcg_at_5:.2f} | {r.index_ms:.0f} ms "
            f"| {r.p50_query_ms:.1f} / {r.p90_query_ms:.1f} ms | {len(r.misses)} |"
        )
        if min_recall_at_5 is not None and r.recall_at_5 < min_recall_at_5:
            below.append(f"{r.retriever} recall@5 {r.recall_at_5:.2f} < {min_recall_at_5:.2f}")
    typer.echo("\n".join(lines))
    if below:
        typer.echo("\n".join(below), err=True)
        raise typer.Exit(EVAL_BELOW_THRESHOLD)


Ledger = Annotated[Path, typer.Option(help="The monitor's append-only JSONL ledger.")]


@monitor_app.command("run")
def monitor_run_cmd(
    repo: Annotated[str, typer.Option(help="owner/name of the repository to watch.")],
    ledger: Ledger = Path("monitor/ledger.jsonl"),
    provider: Provider = ProviderName.RULES,
    model: Model = "claude-opus-5-5",
    effort: Effort = EffortLevel.HIGH,
    sample: Annotated[
        float, typer.Option(min=0.0, max=1.0, help="Share of breaks to triage, by run id hash.")
    ] = 1.0,
    days: Annotated[int, typer.Option(min=1, help="List runs created this many days back.")] = 49,
    since: Annotated[
        str | None,
        typer.Option(
            help="Backfill: list runs created on or after this date (YYYY-MM-DD) or this many "
            "days back (30d). Overrides --days."
        ),
    ] = None,
    max_new: Annotated[int, typer.Option(min=0, help="Triage at most this many new breaks.")] = 50,
    budget_usd: BudgetUsd = 0.5,
    daily_cap_usd: Annotated[
        float,
        typer.Option(
            min=0.0, help="Most this provider spends on triage per UTC day, from the ledger."
        ),
    ] = 1.0,
    cheap_model: Annotated[
        str, typer.Option(help="The ladder's cheap rung. --model is its strong rung.")
    ] = "claude-haiku-5-5",
    exclude_benchmark: Annotated[
        bool, typer.Option(help="Skip runs that are benchmark cases (benchmarks/ci/labels.csv).")
    ] = True,
) -> None:
    """One pass: triage sampled new failed runs, label resolved ones. Read-only on GitHub."""
    now = datetime.now(UTC)
    if since is None:
        start = (now - timedelta(days=days)).date().isoformat()
    elif since.endswith("d") and since[:-1].isdigit():
        start = (now - timedelta(days=int(since[:-1]))).date().isoformat()
    else:
        start = datetime.strptime(since, "%Y-%m-%d").date().isoformat()
    result = asyncio.run(
        monitor_pass(
            repo,
            ledger,
            provider_factory(provider, model, effort, cheap_model)(),
            since=start,
            now=now,
            sample=sample,
            max_new=max_new,
            budget_usd=budget_usd,
            daily_cap_usd=daily_cap_usd,
            exclude=benchmark_runs() if exclude_benchmark else frozenset(),
        )
    )
    typer.echo(result.model_dump_json(indent=2))


@monitor_app.command("canary")
def monitor_canary_cmd(
    ledger: Ledger = Path("monitor/ledger.jsonl"),
    provider: Provider = ProviderName.RULES,
    model: Model = "claude-opus-5-5",
    effort: Effort = EffortLevel.HIGH,
    budget_usd: BudgetUsd = 0.5,
    daily_cap_usd: Annotated[
        float,
        typer.Option(
            min=0.0, help="Most this provider spends per UTC day, live triage and canaries."
        ),
    ] = 1.0,
    cheap_model: Annotated[
        str, typer.Option(help="The ladder's cheap rung. --model is its strong rung.")
    ] = "claude-haiku-5-5",
) -> None:
    """Triage the known-answer canaries (docs/monitor-canaries.csv) once per UTC day and
    append canary rows. They never count toward live precision."""
    result = asyncio.run(
        canary_pass(
            ledger,
            provider_factory(provider, model, effort, cheap_model)(),
            now=datetime.now(UTC),
            budget_usd=budget_usd,
            daily_cap_usd=daily_cap_usd,
        )
    )
    typer.echo(result.model_dump_json(indent=2))


@monitor_app.command("dashboard")
def monitor_dashboard_cmd(
    ledger: Ledger = Path("monitor/ledger.jsonl"),
    out: Annotated[Path, typer.Option(help="Where to write the static HTML page.")] = Path(
        "monitor/index.html"
    ),
    md: Annotated[Path | None, typer.Option(help="Also write the numbers as markdown.")] = None,
) -> None:
    """All-time live numbers per provider, each with its n and interval, as a static page
    for GitHub Pages: precision, coverage, abstention, cost per correct verdict, label
    backlog, and the commit-count rule on the same labelled breaks."""
    from rootcause.application.dashboard import dashboard_html
    from rootcause.application.live import summary_markdown

    now = datetime.now(UTC)
    summaries = live_summaries(ledger, now=now)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(dashboard_html(summaries, now, live_rows(ledger), live_canaries(ledger)))
    body = "\n".join(summary_markdown(s) for s in summaries) or "No verdicts yet.\n"
    if md:
        md.write_text(body)
    typer.echo(body)


@monitor_app.command("freeze")
def monitor_freeze_cmd(
    ledger: Ledger = Path("monitor/ledger.jsonl"),
    month: Annotated[
        str | None, typer.Option(help="YYYY-MM to freeze. Default: the month before this one.")
    ] = None,
    out: Annotated[Path, typer.Option(help="Where the dated sets live.")] = LIVE_SETS,
) -> None:
    """Freeze one month's labelled live breaks into a dated case set, split by repository
    into dev and test. The cut-off is now. Writes nothing when no break qualifies, and
    refuses a month already frozen: a set never changes once committed."""
    now = datetime.now(UTC)
    if month is None:
        month = f"{(now.replace(day=1) - timedelta(days=1)):%Y-%m}"
    try:
        manifest = freeze_month(ledger, month, cutoff=now, out=out)
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e
    if manifest is None:
        typer.echo(f"{month}: no labelled break to freeze; nothing written.")
        return
    sides = {s: sum(c.side == s for c in manifest.cases) for s in ("dev", "test")}
    typer.echo(
        f"{month}: froze {len(manifest.cases)} cases ({sides['dev']} dev, {sides['test']} test) "
        f"into {out / month}; {len(manifest.unreadable)} labelled breaks could not be read back."
    )


@monitor_app.command("report")
def monitor_report_cmd(
    ledger: Ledger = Path("monitor/ledger.jsonl"),
    provider: Annotated[str, typer.Option(help="Which provider's verdicts to report.")] = "rules",
    window_days: Annotated[int, typer.Option(min=1)] = 7,
    baseline_days: Annotated[int, typer.Option(min=1)] = 28,
    min_labels: Annotated[
        int, typer.Option(min=1, help="Labelled verdicts each window needs before comparing.")
    ] = 20,
    min_drop: Annotated[
        float, typer.Option(min=0.0, max=1.0, help="Smallest precision drop worth an alert.")
    ] = 0.10,
    md: Annotated[Path | None, typer.Option(help="Also write the markdown here.")] = None,
    json_out: Annotated[bool, typer.Option("--json", help="Print the report as JSON.")] = False,
    fail_on_alert: Annotated[
        bool, typer.Option("--fail-on-alert", help="Exit 1 when any check alerts.")
    ] = False,
) -> None:
    """Compare the last window with the one before it. A check is ok, alert, or
    insufficient; insufficient means the sample can't tell, and is never read as ok."""
    report = monitor_report(
        ledger,
        provider=provider,
        now=datetime.now(UTC),
        window_days=window_days,
        baseline_days=baseline_days,
        min_labels=min_labels,
        min_drop=min_drop,
    )
    body = monitor_markdown(report)
    if md:
        md.write_text(body)
    typer.echo(report.model_dump_json(indent=2) if json_out else body)
    if fail_on_alert and report.alerting:
        raise typer.Exit(MONITOR_ALERT)


@loop_app.command("propose")
def loop_propose_cmd(
    ledger: Ledger = Path("monitor/ledger.jsonl"),
    out: Annotated[Path | None, typer.Option(help="Write the proposal here as JSON.")] = None,
    md: Annotated[Path | None, typer.Option(help="Also write the evidence table here.")] = None,
) -> None:
    """Each rule's live precision where it fired first, and the state change the stop rule
    calls for. Exit 0 with a change proposed, 3 with none."""
    proposal = loop_propose(ledger)
    body = proposal.markdown()
    typer.echo(body)
    if md:
        md.write_text(body + "\n")
    if out:
        out.write_text(proposal.model_dump_json(indent=2) + "\n")
    if not proposal.changes:
        raise typer.Exit(3)


@loop_app.command("apply")
def loop_apply_cmd(
    proposal_path: Annotated[Path, typer.Option("--proposal", help="From `loop propose --out`.")],
) -> None:
    """Write a proposal's state changes into triage.STATES in this checkout. Run it after
    `loop gate`, on a branch: the gate compares against the states the code has now."""
    apply_proposal(Proposal.model_validate_json(proposal_path.read_text()))


@loop_app.command("gate")
def loop_gate_cmd(
    proposal_path: Annotated[Path, typer.Option("--proposal", help="From `loop propose --out`.")],
    log: Annotated[Path, typer.Option(help="The gate log; this reading is appended.")],
    ledger: Ledger = Path("monitor/ledger.jsonl"),
    md: Annotated[Path | None, typer.Option(help="Also write the reading here.")] = None,
) -> None:
    """Judge a proposal on the newest frozen set's test part, once. Exit 0 better,
    1 regression, 2 insufficient, 4 refused (already read), 5 no set frozen yet."""
    proposal = Proposal.model_validate_json(proposal_path.read_text())
    try:
        reading = loop_gate(ledger, proposal, log, now=datetime.now(UTC))
    except ValueError as e:
        typer.echo(f"refused: {e}", err=True)
        raise typer.Exit(4) from e
    body = (
        reading.markdown()
        if reading
        else "### Gate: insufficient\n\nNo live set is frozen yet, so nothing was read."
    )
    typer.echo(body)
    if md:
        md.write_text(body + "\n")
    raise typer.Exit(GATE_EXIT[reading.outcome] if reading else 5)


@loop_app.command("failures")
def loop_failures_cmd(
    source: Annotated[str, typer.Argument(metavar="SWEEP_DIR:CONFIG")],
) -> None:
    """Every failed run of one configuration, grouped by the check it failed, with what the
    agent said. Read this before writing a test or changing the brief. Calls no model."""
    folder, _, name = source.rpartition(":")
    try:
        answers = sweep_answers(Path(folder), name)
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e
    typer.echo(failures_markdown(name, len(answers.runs), answers.failures))


@loop_app.command("brief")
def loop_brief_cmd(
    spec_path: Annotated[Path, typer.Argument(metavar="SPEC", help="Loop file (YAML).")],
    out: Annotated[
        Path | None, typer.Option(help="Loop directory. Default: results/loops/<name>.")
    ] = None,
    concurrency: Annotated[int, typer.Option(help="Investigations in flight at once.")] = 1,
    dry_run: Annotated[bool, typer.Option(help="Check the loop file and stop.")] = False,
) -> None:
    """Change one line of the brief, run it against the current one, keep it only if it is
    shown to be better, repeat; then read the final cases once. Calls models, within the
    file's max_usd. Resumable. Exit 0 better or holds, 1 regression, 2 insufficient, 3 no
    edit kept, 4 refused, 5 stopped on harness errors."""
    spec = load_brief_loop(spec_path)
    target = out or Path("results/loops") / spec.name
    try:
        tuning, final = check_brief_loop(spec, target)
        per_round, last = 2 * len(tuning) * spec.repeats, 2 * len(final) * spec.final_repeats
        typer.echo(
            f"{spec.name} ({spec.mode}): up to {spec.max_rounds} rounds of {per_round} runs on "
            f"{len(tuning)} tuning cases, then {last} runs on {len(final)} final cases, once. "
            f"Stops before ${spec.max_usd:.2f} at list price."
        )
        if dry_run:
            return
        result = asyncio.run(brief_loop(spec, target, concurrency=concurrency, say=typer.echo))
    except LoopIncompleteError as e:
        typer.echo(f"stopped: {e}", err=True)
        raise typer.Exit(5) from e
    except ValueError as e:
        typer.echo(f"refused: {e}", err=True)
        raise typer.Exit(4) from e
    typer.echo(result.markdown())
    raise typer.Exit(GATE_EXIT[result.verdict])
