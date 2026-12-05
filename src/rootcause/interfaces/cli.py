"""Command line entry points. Built for CI: JSON on request, meaningful exit codes."""

import asyncio
import json
import os
import subprocess
from datetime import UTC, datetime, timedelta
from importlib import metadata
from pathlib import Path
from typing import Annotated

import typer

from rootcause.application.agreement import report_markdown as agreement_markdown
from rootcause.application.diff import compare as compare_results
from rootcause.application.diff import diff_markdown, restrict
from rootcause.application.flywheel import queue_markdown
from rootcause.application.lints import lint_markdown
from rootcause.application.monitor import ReviewVerdict
from rootcause.application.monitor import report_markdown as monitor_markdown
from rootcause.application.triage import failed_jobs, failed_steps, rule_of
from rootcause.composition import (
    CANDIDATES,
    CORPUS,
    EffortLevel,
    Mode,
    ProviderName,
    QueryKind,
    Retrieval,
    TraceExporter,
    agreement_report,
    configure_tracing,
    discover,
    fetch_ci_case,
    investigate,
    ladder_replay,
    load_case,
    load_ci_raw,
    load_sweep_spec,
    monitor_pass,
    monitor_promote,
    monitor_queue,
    monitor_report,
    open_events,
    plan_sweep,
    provider_factory,
    read_results,
    retrieval_eval,
    run_suite,
    run_sweep,
    telemetry_http_app,
    telemetry_server,
    triage_ci,
    write_sweep_report,
)
from rootcause.domain.answers import Diagnosis, Outcome
from rootcause.domain.scenario import Case, TruthClass, category_class

app = typer.Typer(
    no_args_is_help=True,
    add_completion=False,
    epilog="First run, no API key: rootcause investigate scenarios/005-inventory-bad-deploy",
)
monitor_app = typer.Typer(
    no_args_is_help=True,
    help="Online evals: triage live CI failures, label them once the branch goes green, and "
    "alert when precision drops.",
)
app.add_typer(
    monitor_app,
    name="monitor",
    rich_help_panel="Watch production",
    short_help="Triage live CI failures, label them, alert on drops.",
)
MONITOR_ALERT = 1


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
Model = Annotated[str, typer.Option(help="Model id for anthropic and claude-code.")]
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


@app.command(
    "investigate", rich_help_panel="Run the agent", short_help="Investigate one incident scenario."
)
def investigate_cmd(
    scenario: Annotated[
        Path,
        typer.Argument(
            exists=True, file_okay=False, help="Scenario directory, e.g. scenarios/005-*."
        ),
    ],
    provider: Provider = ProviderName.HEURISTIC,
    model: Model = "claude-opus-5-5",
    effort: Effort = EffortLevel.HIGH,
    budget_usd: BudgetUsd = 1.0,
    approve: Annotated[
        bool | None, typer.Option("--approve/--deny", help="Override the scenario's operator.")
    ] = None,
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
        )
    )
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


@app.command(
    "eval",
    rich_help_panel="Evaluate",
    short_help="Grade every scenario once; exit 1 below a pass rate.",
)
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


@app.command(
    "sweep",
    rich_help_panel="Evaluate",
    short_help="Run each configuration of a sweep file several times.",
)
def sweep_cmd(
    spec: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="Sweep file, e.g. sweeps/*.yaml.")
    ],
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


@app.command(
    "report",
    rich_help_panel="Evaluate",
    short_help="Summarize a sweep: intervals, pass^k, cost per solved.",
)
def report_cmd(
    out: Annotated[Path, typer.Argument(help="A sweep results directory.")],
    strict_service: StrictService = False,
) -> None:
    """Summarize a sweep: intervals, pass^k, cost per solved incident, frontier.
    Writes report.md and summary.json next to the rows."""
    try:
        typer.echo(write_sweep_report(out, strict_service=strict_service))
    except ValueError as e:
        raise typer.BadParameter(str(e), param_hint="OUT") from e


@app.command("diff", rich_help_panel="Evaluate", short_help="Did B beat A, or is the gap noise?")
def diff_cmd(
    a: Annotated[
        str, typer.Argument(metavar="A", help="Baseline: a JSONL file, or SWEEP_DIR:CONFIG.")
    ],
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
    json_out: Annotated[bool, typer.Option("--json", help="Print the result as JSON.")] = False,
) -> None:
    """Did B beat A, or is the gap noise? Pairs the two result sets by case. A JSONL file
    has one run per line: {"case": str, "passed": bool, "cost": float, "error": bool},
    cost and error optional. Runs marked as errors count toward cost, not the pass rate."""
    try:
        sides = [(s, read_results(s, strict_service=strict_service)) for s in (a, b)]
        ids = cases.read_text().split() if cases else None
        sides = restrict(sides, truth_class=class_, cases=ids)
        report = compare_results(sides[0], sides[1], intersect=intersect)
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e
    typer.echo(report.model_dump_json(indent=2) if json_out else diff_markdown(report))
    if fail_on_regression and report.verdict == "a_better":
        raise typer.Exit(DIFF_REGRESSION)


@app.command(
    "ladder",
    rich_help_panel="Evaluate",
    short_help="Replay a sweep as a cost ladder; no model calls.",
)
def ladder_cmd(
    sweep_dir: Annotated[Path, typer.Argument(help="A finished sweep results directory.")],
    cheap: Annotated[str, typer.Option(help="Config answering what the rules leave.")],
    strong: Annotated[str, typer.Option(help="Config for answers a lint flags.")],
    out: Annotated[
        Path | None,
        typer.Option(help="Write the ladder's runs here as JSONL, for `rootcause diff`."),
    ] = None,
) -> None:
    """Replay a finished sweep as a triage ladder, with no model calls: the rules
    first, the cheap config where they abstain, the strong config where a lint flags
    the cheap answer. Reads the sweep without writing to it."""
    try:
        result = asyncio.run(ladder_replay(sweep_dir, cheap, strong))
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


@app.command(
    "ci-triage",
    rich_help_panel="Run the agent",
    short_help="Diagnose a failed GitHub Actions run (read-only).",
)
def ci_triage_cmd(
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
) -> None:
    """Investigate a failed GitHub Actions run. Read-only: uses `gh` to fetch, never posts."""
    if raw is not None:
        case = load_ci_raw(raw)
    elif repo and run:
        try:
            case = fetch_ci_case(repo, run, record_to=record)
        except subprocess.CalledProcessError as e:
            detail = (e.stderr or "").strip().splitlines()
            raise typer.BadParameter(
                f"gh could not read run {run} in {repo}"
                + (f": {detail[-1]}" if detail else "")
                + ". Check the run id and `gh auth status`.",
                param_hint="--run",
            ) from e
    else:
        raise typer.BadParameter("pass --repo and --run, or --raw")
    llm = provider_factory(provider, model, effort)()
    result = asyncio.run(
        triage_ci(case, llm, events=open_events(runlog), budget_usd=budget_usd, mode=mode)
    )
    body = ci_comment(case, result.answer, provider=llm.name, outcome=result.outcome)
    typer.echo(body)
    if comment_md:
        comment_md.write_text(body)
    raise typer.Exit(EXIT_CODES[result.outcome])


CI_HEADING = "### CI failure triage"
NO_RULE_FIRED = "No rule fired; this needs a person or a model."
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


def ci_comment(case: Case, d: Diagnosis | None, *, provider: str, outcome: Outcome) -> str:
    """Two or three plain sentences: what failed, whether the change under test caused
    it and which commit, then the log lines behind it, and a one-line footer."""
    rule = rule_of(d.summary) if d is not None else None
    lines = [CI_HEADING, ""]
    if d is None:
        why = NO_RULE_FIRED if provider == "rules" else f"No diagnosis ({outcome})."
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
    by = f"{provider} provider" + (f", rule {rule}" if rule else "")
    if d is None:
        by += ", no rule fired" if provider == "rules" else ""
    else:
        by += ". Review before acting"
    lines += ["", f"<sub>rootcause {_version()}, {by}.</sub>"]
    return "\n".join(lines) + "\n"


@app.command(
    "mcp", rich_help_panel="Serve over MCP", short_help="Serve rootcause to coding agents (stdio)."
)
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


@app.command(
    "telemetry-mcp",
    rich_help_panel="Serve over MCP",
    short_help="Serve one scenario's telemetry tools (stdio).",
)
def telemetry_mcp_cmd(
    scenario: Annotated[
        Path,
        typer.Argument(
            exists=True, file_okay=False, help="Scenario directory, e.g. scenarios/005-*."
        ),
    ],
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


@app.command(
    "telemetry-http",
    rich_help_panel="Serve over MCP",
    short_help="Serve every scenario's telemetry over HTTP.",
)
def telemetry_http_cmd(
    scenarios: Annotated[Path, typer.Option(help="Directory of scenarios.")] = Path("scenarios"),
    host: str = "0.0.0.0",
    port: int = 8000,
) -> None:
    """Serve every scenario's read-only telemetry tools over streamable HTTP, for a public
    deployment: /scenarios/<dir>/mcp per scenario and /healthz. Never serves rollback."""
    import uvicorn

    uvicorn.run(telemetry_http_app(scenarios.resolve()), host=host, port=port)


@app.command(
    "retrieval-eval",
    rich_help_panel="Evaluate",
    short_help="Score postmortem search: recall@k, MRR, nDCG.",
)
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
    max_new: Annotated[int, typer.Option(min=0, help="Triage at most this many new breaks.")] = 50,
    budget_usd: BudgetUsd = 0.5,
    raw_dir: Annotated[
        Path | None,
        typer.Option(help="Keep each triaged run here, so `monitor promote` can use it later."),
    ] = None,
) -> None:
    """One pass: triage sampled new failed runs, label resolved ones. Read-only on GitHub."""
    now = datetime.now(UTC)
    since = (now - timedelta(days=days)).date().isoformat()
    result = asyncio.run(
        monitor_pass(
            repo,
            ledger,
            provider_factory(provider, model, effort)(),
            since=since,
            now=now,
            sample=sample,
            max_new=max_new,
            budget_usd=budget_usd,
            raw_dir=raw_dir,
        )
    )
    typer.echo(result.model_dump_json(indent=2))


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


@monitor_app.command("queue")
def monitor_queue_cmd(
    ledger: Ledger = Path("monitor/ledger.jsonl"),
    correct_rate: Annotated[
        float,
        typer.Option(
            min=0.0, max=1.0, help="Share of correct, labelled verdicts to queue as a check."
        ),
    ] = 0.1,
    rules_provider: Annotated[
        str, typer.Option(help="The provider whose verdicts count as the rules' answer.")
    ] = "rules",
    json_out: Annotated[bool, typer.Option("--json", help="Print the queue as JSON.")] = False,
) -> None:
    """Verdicts a person should review: each one the automatic label calls wrong, each one
    that disagrees with the rules provider, and a random share of the ones labelled right.
    Runs already reviewed are left out."""
    items = monitor_queue(ledger, correct_rate=correct_rate, rules_provider=rules_provider)
    if json_out:
        typer.echo(json.dumps([i.model_dump(mode="json") for i in items], indent=2))
    else:
        typer.echo(queue_markdown(items))


@monitor_app.command("promote")
def monitor_promote_cmd(
    run_id: Annotated[int, typer.Argument(metavar="RUN_ID", help="The failed run's id.")],
    verdict: Annotated[
        ReviewVerdict,
        typer.Option(help="Was the automatic label right, wrong, or can't you tell?"),
    ],
    note: Annotated[str, typer.Option(help="What you checked. Required.")],
    ledger: Ledger = Path("monitor/ledger.jsonl"),
    repo: Annotated[
        str | None, typer.Option(help="owner/name, when the run id is in several.")
    ] = None,
    raw_dir: Annotated[
        Path | None,
        typer.Option(help="Where `monitor run --raw-dir` kept the runs. Default: LEDGER/../raw."),
    ] = None,
    candidates: Annotated[
        Path, typer.Option(help="Where promoted cases and their review rows go.")
    ] = CANDIDATES,
    truth_class: Annotated[
        TruthClass | None,
        typer.Option(help="With --verdict wrong: the true class (change or not_change)."),
    ] = None,
    category: Annotated[
        str | None,
        typer.Option(
            help="The true category: bad_code_deploy, config_change, "
            "infrastructure or dependency_failure."
        ),
    ] = None,
    commit: Annotated[
        str | None, typer.Option(help="With a change truth: the guilty commit (7+ hex chars).")
    ] = None,
) -> None:
    """Record a person's review of one run's automatic label. Right or wrong (with the
    true class) writes the case under benchmarks/ci/candidates/ with the reviewed truth;
    uncertain records the review only. An unreviewed label never enters the benchmark."""
    try:
        done = monitor_promote(
            ledger,
            run_id,
            verdict=verdict,
            note=note,
            now=datetime.now(UTC),
            repo=repo,
            raw_dir=raw_dir,
            candidates=candidates,
            truth_class=truth_class,
            category=category,
            commit=commit,
        )
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e
    typer.echo(done.model_dump_json(indent=2))


@app.command(
    "agreement",
    rich_help_panel="Watch production",
    short_help="Does the frozen benchmark still predict production?",
)
def agreement_cmd(
    offline: Annotated[
        list[str],
        typer.Option(
            help="SWEEP_DIR:CONFIG[=PROVIDER], repeatable. PROVIDER is the name the ledger "
            "records for this configuration; default CONFIG."
        ),
    ],
    ledger: Ledger = Path("monitor/ledger.jsonl"),
    bench: Annotated[Path, typer.Option(help="The versioned benchmark.")] = Path("benchmarks/ci"),
    frozen_at: Annotated[
        list[str] | None,
        typer.Option(
            help="VERSION=DATE (ISO, UTC when no offset), repeatable. Default: the commit "
            "date of the version's manifest."
        ),
    ] = None,
    window_days: Annotated[int, typer.Option(min=1)] = 7,
    min_labels: Annotated[
        int, typer.Option(min=1, help="Labels a window needs to count as usable.")
    ] = 20,
    min_windows: Annotated[
        int, typer.Option(min=3, help="Usable windows a half-life fit needs.")
    ] = 4,
    effect: Annotated[
        float | None,
        typer.Option(
            min=0.001,
            max=1.0,
            help="The gap (fraction) the half-life is defined at. Default: the distance "
            "from the offline rate to the edge of its 95% interval.",
        ),
    ] = None,
    md: Annotated[Path | None, typer.Option(help="Also write the markdown here.")] = None,
    json_out: Annotated[bool, typer.Option("--json", help="Print the report as JSON.")] = False,
) -> None:
    """How fast does a frozen benchmark stop predicting production? Per window: live
    accuracy with a Wilson interval beside the offline pass rate of the version current
    then, the gap, Kendall tau between configurations, and the half-life since the
    freeze. Says "not enough data", with the labels it needs, rather than fit too few."""
    frozen: dict[int, datetime] = {}
    for item in frozen_at or []:
        version, sep, date = item.partition("=")
        try:
            when = datetime.fromisoformat(date)
            frozen[int(version)] = when if when.tzinfo else when.replace(tzinfo=UTC)
        except ValueError as e:
            raise typer.BadParameter(f"{item!r}: need VERSION=ISO-DATE") from e
        if not sep:
            raise typer.BadParameter(f"{item!r}: need VERSION=ISO-DATE")
    try:
        report = agreement_report(
            ledger,
            offline,
            now=datetime.now(UTC),
            bench=bench,
            frozen=frozen,
            window_days=window_days,
            min_labels=min_labels,
            min_windows=min_windows,
            effect=effect,
        )
    except ValueError as e:
        raise typer.BadParameter(str(e)) from e
    body = agreement_markdown(report)
    if md:
        md.write_text(body)
    typer.echo(report.model_dump_json(indent=2) if json_out else body)
