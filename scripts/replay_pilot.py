"""Phase 0 of the harness replay eval (docs/harness-replay.md): the pilot.

    uv run python scripts/replay_pilot.py oracle   # prove each signature; write manifest.json
    uv run python scripts/replay_pilot.py run      # cases x arms, inside the spend limits
    uv run python scripts/replay_pilot.py report   # raw counts, cost, paired diff, estimate

`run` and `report` take --out (default: the pilot directory), so that a run on another
model (for example `--model opus --arms full --out benchmarks/harness/pilot/opus`) keeps
its own ledger and results.

Cases are in benchmarks/harness/pilot/<id>/. Each run happens in a sealed clone under
--work, never in this checkout. The ledger (ledger.jsonl) records every `claude -p` call
before it starts; `run` refuses a call that could pass --max-calls or --max-usd, counting
a call with no reported cost at its full --cap. Results go to runs.jsonl.
"""

import argparse
import json
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from rootcause.adapters.replay_worktree import (
    harness_from,
    load_cases,
    oracle_exits,
    run_case,
)
from rootcause.application.diff import compare
from rootcause.application.replay import (
    LedgerEntry,
    cost_summary,
    counts,
    estimate,
    may_call,
    oracle_verdict,
    to_records,
)
from rootcause.domain.replay import ARMS, Arm, ReplayRun

ROOT = Path(__file__).resolve().parent.parent
PILOT = ROOT / "benchmarks" / "harness" / "pilot"
MANIFEST_FILE = "manifest.json"


def repo_path(args: argparse.Namespace, repo: str) -> Path:
    """This checkout for rootcause cases, else the clone under --clones."""
    name = repo.split("/")[-1]
    if name == ROOT.name:
        return ROOT
    if not args.clones:
        sys.exit(f"{repo}: pass --clones DIR with a full-history clone named {name}")
    return Path(args.clones) / name


LEDGER_FILE, RUNS_FILE = "ledger.jsonl", "runs.jsonl"
# The MVP plan in docs/harness-replay.md, section 8: 144 case runs + 72 control runs.
MVP_RUNS, MVP_PARALLEL = 216, 4


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def _append(path: Path, obj: dict) -> None:
    with path.open("a") as f:
        f.write(json.dumps(obj, sort_keys=True) + "\n")


def cmd_oracle(args: argparse.Namespace) -> int:
    rows, ok = [], True
    cases_dir = Path(args.cases).resolve()
    old = cases_dir / MANIFEST_FILE
    kept = json.loads(old.read_text())["cases"] if old.exists() and args.case else []
    for case, case_dir, h in load_cases(cases_dir):
        if args.case and case.id not in args.case:
            continue
        t0 = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="replay-oracle-") as tmp:
            try:
                bad, good = oracle_exits(repo_path(args, case.repo), case, case_dir, Path(tmp))
            except RuntimeError as e:  # a patch that does not apply: the case cannot be judged
                print(f"{case.id}: {e}", flush=True)
                bad = good = None
        seconds = round(time.monotonic() - t0, 1)
        verdict = oracle_verdict(bad, good)
        ok &= verdict == "killed"
        rows.append(
            {
                "id": case.id,
                "repo": case.repo,
                "kind": case.kind,
                "case_hash": h,
                "bad_exit": bad,
                "good_exit": good,
                "oracle": verdict,
                "oracle_s": seconds,  # two sealed trees and two signature runs
            }
        )
        print(f"{case.id:32} bad={bad} good={good} {verdict}", flush=True)
    version = subprocess.run([args.claude, "--version"], capture_output=True, text=True).stdout
    (cases_dir / MANIFEST_FILE).write_text(
        json.dumps(
            {
                "version": cases_dir.name,
                "model": args.model,
                "claude_code": version.strip(),
                "harness_rev": subprocess.run(
                    ["git", "rev-parse", args.harness_rev], cwd=ROOT, capture_output=True, text=True
                ).stdout.strip(),
                "cases": sorted(
                    [r for r in kept if r["id"] not in {x["id"] for x in rows}] + rows,
                    key=lambda r: r["id"],
                ),
            },
            indent=2,
        )
        + "\n"
    )
    return 0 if ok else 1


def cmd_run(args: argparse.Namespace) -> int:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    LEDGER, RUNS = out / LEDGER_FILE, out / RUNS_FILE
    manifest = json.loads((Path(args.cases) / MANIFEST_FILE).read_text())
    frozen = {r["id"]: r for r in manifest["cases"]}
    cases = [
        (c, h) for c, _, h in load_cases(Path(args.cases)) if not args.case or c.id in args.case
    ]
    for c, h in cases:
        if frozen.get(c.id, {}).get("case_hash") != h:
            sys.exit(f"{c.id}: case changed since the manifest was written")
        if frozen[c.id]["oracle"] != "killed":
            sys.exit(f"{c.id}: oracle is {frozen[c.id]['oracle']}, not killed")
    harness = harness_from(ROOT, args.harness_rev)
    done = {(r["case"], r["arm"]) for r in _read_jsonl(RUNS)}
    arms: list[Arm] = [a for a in ARMS if a in args.arms.split(",")]
    todo = [(c, a) for c, _ in cases for a in arms if (c.id, a) not in done]
    lock = threading.Lock()

    def one(item: tuple) -> None:
        case, arm = item
        run_id = f"{case.id}--{arm}"
        with lock:
            entries = [LedgerEntry.model_validate(e) for e in _read_jsonl(LEDGER)]
            entries = _latest(entries)
            if not may_call(
                entries, max_calls=args.max_calls, max_usd=args.max_usd, cap_usd=args.cap
            ):
                print(f"STOP before {run_id}: limit reached", flush=True)
                return
            n = sum(1 for e in entries if e.run_id.startswith(run_id))
            run_id = f"{run_id}--{n + 1}"
            _append(LEDGER, LedgerEntry(run_id=run_id).model_dump())
        work = Path(args.work) / run_id
        print(f"start {run_id}", flush=True)
        try:
            run, raw = run_case(
                case,
                arm,
                repo=repo_path(args, case.repo),
                harness=harness,
                work=work,
                claude=args.claude,
                model=args.model,
                budget_usd=args.cap,
            )
        except Exception as e:
            # The ledger keeps the start line, so the call counts at its whole cap.
            print(f"ERROR {run_id}: {e}", flush=True)
            raise
        with lock:
            _append(
                LEDGER, LedgerEntry(run_id=run_id, cost_usd=run.cost_usd, done=True).model_dump()
            )
            _append(
                RUNS,
                run.model_dump()
                | {"run_id": run_id, "models": sorted(raw.get("modelUsage") or {})},
            )
        print(
            f"done {run_id}: ${run.cost_usd} {run.duration_s:.0f}s turns={run.turns} "
            f"stop={run.stop} sig={run.signature_exit} task={run.task_check_exit} "
            f"diff={run.diff_lines}",
            flush=True,
        )

    with ThreadPoolExecutor(max_workers=args.parallel) as pool:
        list(pool.map(one, todo))
    return 0


def _latest(entries: list[LedgerEntry]) -> list[LedgerEntry]:
    """One entry per call: the finished line when there is one, else the start line."""
    by_id: dict[str, LedgerEntry] = {}
    for e in entries:
        if e.run_id not in by_id or e.done:
            by_id[e.run_id] = e
    return list(by_id.values())


def cmd_report(args: argparse.Namespace) -> int:
    rows = _read_jsonl(Path(args.out) / RUNS_FILE)
    runs = [
        ReplayRun.model_validate({k: v for k, v in r.items() if k in ReplayRun.model_fields})
        for r in rows
    ]
    out: dict = {"runs": [r.model_dump() for r in runs]}
    out["counts"] = [c.model_dump() for c in counts(runs)]
    cs = cost_summary(runs)
    out["cost"] = cs.model_dump()
    usd, hours = estimate(
        runs=MVP_RUNS, usd_per_run=cs.mean_usd, min_per_run=cs.mean_min, parallel=MVP_PARALLEL
    )
    cap_usd, _ = estimate(
        runs=MVP_RUNS, usd_per_run=cs.max_usd, min_per_run=cs.max_min, parallel=MVP_PARALLEL
    )
    out["mvp"] = {"runs": MVP_RUNS, "usd_mean_based": usd, "hours": hours, "usd_max_based": cap_usd}
    paired = sorted(
        {r.case for r in runs if r.arm == "off"} & {r.case for r in runs if r.arm == "full"}
    )
    if len(paired) >= 2:
        rep = compare(
            ("off", to_records([r for r in runs if r.case in paired], "off")),
            ("full", to_records([r for r in runs if r.case in paired], "full")),
        )
        out["diff"] = rep.model_dump()
    (Path(args.out) / "summary.json").write_text(json.dumps(out, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k: out[k] for k in ("counts", "cost", "mvp")}, indent=2))
    if "diff" in out:
        d = out["diff"]
        print(f"diff: cases={d['cases']} verdict={d['verdict']}")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--claude", default="claude")
    p.add_argument("--model", default="sonnet")
    p.add_argument("--harness-rev", default="HEAD")
    p.add_argument("--cases", default=str(PILOT), help="Directory of case directories.")
    p.add_argument("--clones", help="Full-history clones of the cases' other repositories.")
    sub = p.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("oracle")
    o.add_argument("--case", action="append", help="Check only this case id (repeatable).")
    r = sub.add_parser("run")
    r.add_argument("--work", required=True, help="Directory outside this checkout.")
    r.add_argument("--arms", default="off,full")
    r.add_argument("--case", action="append", help="Run only this case id (repeatable).")
    r.add_argument("--cap", type=float, default=2.0, help="--max-budget-usd per call.")
    r.add_argument("--max-calls", type=int, default=16)
    r.add_argument("--max-usd", type=float, default=30.0)
    r.add_argument("--parallel", type=int, default=2)
    rep = sub.add_parser("report")
    for q in (r, rep):
        q.add_argument("--out", default=str(PILOT), help="Directory for runs, ledger, summary.")
    args = p.parse_args()
    if args.cmd == "run" and Path(args.work).resolve().is_relative_to(ROOT):
        sys.exit("--work must be outside this checkout")
    return {"oracle": cmd_oracle, "run": cmd_run, "report": cmd_report}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
