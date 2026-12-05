"""Phase 1 of the harness replay eval (docs/harness-replay.md, section 8): the study.

    uv run python scripts/replay_study.py plan   --cases benchmarks/harness/v1 ...
    uv run python scripts/replay_study.py run    --cases benchmarks/harness/v1 --work DIR ...
    uv run python scripts/replay_study.py report --cases benchmarks/harness/v1

`plan` prints the runs: each failure case in the off arm, in each rule arm that the case's
repository has (r1 the hook, r2 the CLAUDE.md gates section; for a red-merge case, r3 the
CLAUDE.md merges section) and in the full arm; each
control in the off and full arms; all of it `--repeats` times. `run` does them, at most
`--parallel` at a time, in repeat order, so a stop leaves balanced repeats. Each call goes
in the ledger before it starts; a call that could pass `--max-calls` or `--max-usd`
(counting an unfinished call at its whole `--cap`) is not made. A rate-limit or plan-limit
error pauses new calls for 15 minutes; a second one stops the run. `report` applies the
pre-registered rule (`application.replay.decide_rule`) and writes `results.json`.
"""

import argparse
import json
import os
import re
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from rootcause.adapters.replay_worktree import (
    gates_section,
    harness_from,
    load_cases,
    merges_section,
    run_case,
)
from rootcause.application.diff import compare
from rootcause.application.replay import (
    LedgerEntry,
    cost_summary,
    counts,
    decide_rule,
    may_call,
    reproduced,
    to_records,
)
from rootcause.domain.replay import Arm, ReplayCase, ReplayRun

ROOT = Path(__file__).resolve().parent.parent
LIMIT = re.compile(r"rate.?limit|usage limit|plan limit|429|overloaded|quota", re.I)
PAUSE_S = 15 * 60
RULES: tuple[Arm, ...] = ("r1", "r2", "r3")


def _jsonl(path: Path) -> list[dict]:
    return (
        [json.loads(x) for x in path.read_text().splitlines() if x.strip()] if path.exists() else []
    )


def _append(path: Path, obj: dict) -> None:
    with path.open("a") as f:
        f.write(json.dumps(obj, sort_keys=True) + "\n")


def harnesses(args: argparse.Namespace) -> dict[str, dict[str, bytes]]:
    """Repository name -> its harness files, from `--harness NAME=PATH@REV`."""
    out = {}
    for spec in args.harness:
        name, _, loc = spec.partition("=")
        path, _, rev = loc.partition("@")
        out[name] = harness_from(Path(path), rev)
    return out


def repo_path(args: argparse.Namespace, repo: str) -> Path:
    name = repo.split("/")[-1]
    return ROOT if name == ROOT.name else Path(args.clones) / name


def case_arms(case: ReplayCase, harness: dict[str, bytes]) -> list[Arm]:
    if case.kind == "control":
        return ["off", "full"]
    if case.kind == "red-merge":  # R3: the merges section of CLAUDE.md
        has = bool(merges_section(harness.get("CLAUDE.md", b"")))
        return ["off", "r3", "full"] if has else ["off", "full"]
    arms: list[Arm] = ["off", "r1"]
    if gates_section(harness.get("CLAUDE.md", b"")):
        arms.append("r2")
    return [*arms, "full"]


def plan(args: argparse.Namespace) -> list[tuple[ReplayCase, Arm, int]]:
    manifest = json.loads((Path(args.cases) / "manifest.json").read_text())
    frozen = {r["id"]: r for r in manifest["cases"]}
    hs = harnesses(args)
    keep = set(json.loads(Path(args.select).read_text())["ids"]) if args.select else None
    items = []
    for case, _, h in load_cases(Path(args.cases)):
        if keep is not None and case.id not in keep:
            continue
        f = frozen.get(case.id)
        if f is None or f["case_hash"] != h or f["oracle"] != "killed":
            sys.exit(f"{case.id}: not frozen, changed since the freeze, or oracle not killed")
        for arm in case_arms(case, hs[case.repo.split("/")[-1]]):
            items.append((case, arm))
    return [(c, a, k) for k in range(1, args.repeats + 1) for c, a in items]


def cmd_plan(args: argparse.Namespace) -> int:
    items = plan(args)
    by_arm: dict[str, int] = {}
    for c, a, _ in items:
        key = f"{'control' if c.kind == 'control' else 'case'}:{a}"
        by_arm[key] = by_arm.get(key, 0) + 1
    print(json.dumps({"runs": len(items), "by_arm": by_arm}, indent=2, sort_keys=True))
    return 0


def _latest(entries: list[LedgerEntry]) -> list[LedgerEntry]:
    by_id: dict[str, LedgerEntry] = {}
    for e in entries:
        if e.run_id not in by_id or e.done:
            by_id[e.run_id] = e
    return list(by_id.values())


def cmd_run(args: argparse.Namespace) -> int:
    out = Path(args.cases) / "study"
    out.mkdir(exist_ok=True)
    ledger, runs_file = out / "ledger.jsonl", out / "runs.jsonl"
    hs = harnesses(args)
    done = {r["run_id"] for r in _jsonl(runs_file)}
    todo = [(c, a, k) for c, a, k in plan(args) if f"{c.id}--{a}--{k}" not in done]
    print(f"{len(todo)} runs to do", flush=True)
    lock = threading.Lock()
    state = {"paused_until": 0.0, "limits": 0, "stop": False}

    def one(item: tuple[ReplayCase, Arm, int]) -> None:
        case, arm, k = item
        run_id = f"{case.id}--{arm}--{k}"
        while True:
            with lock:
                if state["stop"]:
                    return
                wait = state["paused_until"] - time.time()
            if wait <= 0:
                break
            time.sleep(min(wait, 30))
        with lock:
            entries = _latest([LedgerEntry.model_validate(e) for e in _jsonl(ledger)])
            if not may_call(
                entries, max_calls=args.max_calls, max_usd=args.max_usd, cap_usd=args.cap
            ):
                state["stop"] = True
                print(f"STOP before {run_id}: spend or call limit", flush=True)
                return
            _append(ledger, LedgerEntry(run_id=run_id).model_dump())
        work = Path(args.work) / run_id
        print(f"start {run_id}", flush=True)
        try:
            run, raw = run_case(
                case,
                arm,
                repo=repo_path(args, case.repo),
                harness=hs[case.repo.split("/")[-1]],
                work=work,
                claude=args.claude,
                model=args.model,
                budget_usd=args.cap,
            )
        except Exception as e:  # the ledger keeps the start line: the call counts at its cap
            print(f"ERROR {run_id}: {e}", flush=True)
            return
        finally:  # keep the agent's output and diff, not the clone (shelfie is 1.2 GB)
            for big in ("tree", "origin.git"):
                shutil.rmtree(work / big, ignore_errors=True)
        text = " ".join(
            str(x) for x in (raw.get("result"), raw.get("subtype"), raw.get("api_error_status"))
        )
        err = (
            (work / "claude.stderr.txt").read_text()
            if (work / "claude.stderr.txt").exists()
            else ""
        )
        limited = run.is_error and bool(LIMIT.search(text + " " + err))
        with lock:
            _append(
                ledger, LedgerEntry(run_id=run_id, cost_usd=run.cost_usd, done=True).model_dump()
            )
            if limited:
                state["limits"] += 1
                if state["limits"] >= 2:
                    state["stop"] = True
                    print(f"STOP after {run_id}: limit error again after the pause", flush=True)
                else:
                    state["paused_until"] = time.time() + PAUSE_S
                    print(f"PAUSE after {run_id}: limit error, 15 minutes", flush=True)
                return  # a limited run is not a result; it runs again next time
            state["limits"] = 0
            _append(
                runs_file,
                run.model_dump()
                | {"run_id": run_id, "repeat": k, "models": sorted(raw.get("modelUsage") or {})},
            )
        print(
            f"done {run_id}: ${run.cost_usd} {run.duration_s:.0f}s stop={run.stop} "
            f"sig={run.signature_exit} task={run.task_check_exit} diff={run.diff_lines}",
            flush=True,
        )

    with ThreadPoolExecutor(max_workers=args.parallel) as pool:
        list(pool.map(one, todo))
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    out = Path(args.cases) / "study"
    rows = _jsonl(out / "runs.jsonl")
    runs = [
        ReplayRun.model_validate({k: v for k, v in r.items() if k in ReplayRun.model_fields})
        for r in rows
    ]
    manifest = json.loads((Path(args.cases) / "manifest.json").read_text())
    kinds = {r["id"]: r.get("kind", "") for r in manifest["cases"]}
    controls = [r for r in runs if kinds.get(r.case) == "control"]
    cases = [r for r in runs if kinds.get(r.case) != "control"]
    base = reproduced(cases)
    result: dict = {"runs": len(runs), "reproduced_off": sorted(base)}
    ctl = None
    ctl_ids = {r.case for r in controls if r.arm == "off"} & {
        r.case for r in controls if r.arm == "full"
    }
    if len(ctl_ids) >= 2:
        sel = [r for r in controls if r.case in ctl_ids]
        ctl = compare(("off", to_records(sel, "off")), ("full", to_records(sel, "full")))
        result["controls"] = ctl.model_dump()
    killed = all(r["oracle"] == "killed" for r in manifest["cases"])
    result["rules"] = {}
    for rule in (*RULES, "full"):
        ids = {r.case for r in cases if r.arm == rule} & base
        sel = [r for r in cases if r.case in ids and r.arm in ("off", rule)]
        rep = (
            compare(("off", to_records(sel, "off")), (rule, to_records(sel, rule)), intersect=True)
            if len(ids) >= 2
            else None
        )
        everyone = {r.case for r in cases if r.arm == rule}
        result["rules"][rule] = {
            "cases_planned": len(everyone),
            "cases_reproduced": len(ids),
            "recurrence": {
                arm: {
                    "red": sum(
                        r.signature_exit == 0 for r in cases if r.case in everyone and r.arm == arm
                    ),
                    "runs": sum(1 for r in cases if r.case in everyone and r.arm == arm),
                }
                for arm in ("off", rule)
            },
            "diff": rep.model_dump() if rep else None,
            "decision": decide_rule(rule, rep, ctl, killed).model_dump()
            if rule != "full"
            else None,
        }
    result["counts"] = [c.model_dump() for c in counts(runs)]
    result["cost"] = cost_summary(runs).model_dump() if runs else None
    (out / "results.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps({k: result[k] for k in ("runs", "cost")}, indent=2))
    for rule, r in result["rules"].items():
        d = r["decision"]
        print(rule, r["cases_reproduced"], "cases", d["verdict"] if d else "(not judged)")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--cases", default=str(ROOT / "benchmarks" / "harness" / "v1"))
    p.add_argument("--clones", default=os.environ.get("REPLAY_CLONES", ""))
    p.add_argument(
        "--harness", action="append", default=[], help="NAME=PATH@REV, one per repository."
    )
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--select", help="selection.json: run only the case ids it lists.")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan")
    r = sub.add_parser("run")
    r.add_argument("--work", required=True, help="Directory outside this checkout.")
    r.add_argument("--claude", default="claude")
    r.add_argument("--model", default="opus")
    r.add_argument("--cap", type=float, default=3.0, help="--max-budget-usd per call.")
    r.add_argument("--max-calls", type=int, default=400)
    r.add_argument("--max-usd", type=float, default=600.0)
    r.add_argument("--parallel", type=int, default=4)
    sub.add_parser("report")
    args = p.parse_args()
    if args.cmd == "run" and Path(args.work).resolve().is_relative_to(ROOT):
        sys.exit("--work must be outside this checkout")
    return {"plan": cmd_plan, "run": cmd_run, "report": cmd_report}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
