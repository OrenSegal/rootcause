"""Run the prose judge on recorded answers, whole and with one planted error each.

    uv run python scripts/judge_eval.py run dev --model claude-sonnet-5-6 --out DIR
    uv run python scripts/judge_eval.py report DIR

`run` calls a model through headless Claude Code and appends one row per item, so a
stopped run picks up where it left off. `report` reads the rows and calls nothing.
Design and decision rule: docs/judge-prereg.md."""

import argparse
import asyncio
import json
import random
import sqlite3
from dataclasses import replace
from pathlib import Path
from typing import Any

from rootcause.adapters.claude_code_completion import CompletionError, spawn_claude
from rootcause.adapters.fixtures import load_case
from rootcause.application import judge
from rootcause.application.stats import wilson
from rootcause.domain.answers import Diagnosis

ROOT = Path(__file__).resolve().parent.parent
SWEEPS = {"dev": "ci-dev-brief-2026-11-23", "test": "ci-test-2026-11-23"}
AUTHOR = "claude-haiku-5-5"
SEED = 20261230
EXCLUDED = "ci-anyio-"  # printed while the judge was being designed (docs/judge-prereg.md)


def answers(split: str) -> list[tuple[str, Diagnosis]]:
    """One recorded Haiku answer per case: the first run that answered, in start order."""
    db = sqlite3.connect(ROOT / "results/sweeps" / SWEEPS[split] / "runs.sqlite")
    out: dict[str, Diagnosis] = {}
    for case, payload in db.execute(
        "select scenario_id, payload from runs join events using (run_id)"
        " where kind = 'outcome' and provider like ? order by scenario_id, started_at, run_id",
        (f"%{AUTHOR}%",),
    ):
        answer = json.loads(payload).get("answer")
        if answer and case not in out and not case.startswith(EXCLUDED):
            out[case] = Diagnosis.model_validate(answer)
    return sorted(out.items())


def items(split: str) -> list[dict[str, Any]]:
    """Each answer as recorded, then with one planted error. The kinds rotate, so each
    gets about a third of the cases; a kind that finds nothing to break passes its turn on."""
    out: list[dict[str, Any]] = []
    for i, (case, answer) in enumerate(answers(split)):
        shown = judge.records(load_case(ROOT / "benchmarks/ci" / split / case).store, answer)
        whole = {"id": case, "arm": "as_recorded", "shown": shown, "summary": answer.summary}
        out.append(whole)
        for turn in range(len(judge.KINDS)):
            kind = judge.KINDS[(i + turn) % len(judge.KINDS)]
            p = judge.plant(answer.summary, shown, kind, random.Random(f"{SEED}:{case}:{kind}"))
            if p:
                item = {"id": case, "arm": "planted", "shown": shown, "summary": p.summary}
                out.append(item | {"plant": p})
                # The same place in the unbroken text: a finding there is a false catch.
                whole["plant"] = replace(p, summary=answer.summary, after=p.before)
                break
    return out


async def ask(model: str, item: dict[str, Any]) -> dict[str, Any]:
    cmd = [
        "claude", "-p", "--system-prompt", judge.BRIEF, "--model", model, "--effort", "medium",
        "--tools", "", "--setting-sources", "", "--strict-mcp-config",
        "--json-schema", json.dumps(judge.SCHEMA), "--output-format", "json",
        "--no-session-persistence",
    ]  # fmt: skip
    row: dict[str, Any] = {"id": item["id"], "arm": item["arm"], "model": model}
    plant: judge.Plant | None = item.get("plant")
    if plant:
        row |= {"kind": plant.kind, "before": plant.before, "after": plant.after}
    row["string_check"] = judge.string_check(item["summary"], item["shown"])
    try:
        reply = json.loads(await spawn_claude(cmd, judge.prompt(item["shown"], item["summary"])))
        verdict = judge.Verdict.model_validate(reply["structured_output"])
    except (CompletionError, ValueError, KeyError) as e:
        return row | {"error": f"{type(e).__name__}: {e}"[:300]}
    found = verdict.grounded(item["summary"], item["shown"])
    return row | {
        "findings": [c.model_dump() for c in found],
        "ungrounded": len(verdict.contradictions) - len(found),
        "caught": plant.caught_by(found) if plant else None,
        "cost_usd": reply.get("total_cost_usd", 0.0),
        "served_by": sorted(reply.get("modelUsage", {})),
    }


async def run(split: str, model: str, out: Path, cap: float, workers: int) -> None:
    path = out / f"{model}.jsonl"
    rows = [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []
    done = {(r["id"], r["arm"]) for r in rows if "error" not in r}
    spent = sum(r.get("cost_usd", 0.0) for r in rows)
    todo = [x for x in items(split) if (x["id"], x["arm"]) not in done]
    gate = asyncio.Semaphore(workers)

    async def one(item: dict[str, Any]) -> None:
        nonlocal spent
        async with gate:
            if spent >= cap:
                return
            row = await ask(model, item)
            spent += row.get("cost_usd", 0.0)
            with path.open("a") as f:
                f.write(json.dumps(row) + "\n")

    await asyncio.gather(*(one(x) for x in todo))
    print(f"{model}: {len(todo)} items asked, ${spent:.2f} at list price")


def cell(k: int, n: int) -> str:
    if not n:
        return "n/a"
    lo, hi = wilson(k, n)
    return f"{k} of {n}, {k / n:.0%} ({lo:.0%} to {hi:.0%})"


def report(out: Path) -> str:
    """A planted item with no verdict counts as missed. A catch is net when the judge did
    not already flag the same words in the unbroken answer."""
    head = "| judge | error kind | caught | caught, net | same words flagged when unbroken |"
    lines, notes = [head, "|---|---|---|---|---|"], []
    for path in sorted(out.glob("*.jsonl")):
        rows = [json.loads(x) for x in path.read_text().splitlines()]
        kept = {(r["id"], r["arm"]): r for r in rows}  # a retry replaces the failed row
        whole = {r["id"]: r for r in kept.values() if r["arm"] == "as_recorded"}
        planted = [r for r in kept.values() if r["arm"] == "planted"]
        for kind in judge.KINDS:
            mine = [r for r in planted if r["kind"] == kind]
            hit = [bool(r.get("caught")) for r in mine]
            before = [bool(whole.get(r["id"], {}).get("caught")) for r in mine]
            net = sum(h and not b for h, b in zip(hit, before, strict=True))
            n = len(mine)
            lines.append(
                f"| {path.stem} | {kind} | {cell(sum(hit), n)} | {cell(net, n)} |"
                f" {cell(sum(before), n)} |"
            )
        flagged = sum(bool(r.get("findings")) for r in whole.values())
        unknown = sum(bool(r["string_check"]) for r in whole.values())
        cost = sum(r.get("cost_usd", 0.0) for r in rows)
        notes += [
            f"- {path.stem}: flags {cell(flagged, len(whole))} of the recorded answers; the"
            f" string check flags {cell(unknown, len(whole))}. Neither is a false-alarm rate.",
            f"- {path.stem}: ${cost:.2f} at list price;"
            f" {sum(r.get('ungrounded', 0) for r in kept.values())} findings dropped as"
            f" ungrounded; {sum('error' in r for r in kept.values())} items without a verdict.",
        ]
    return "\n".join([*lines, "", *notes, ""])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("split", choices=SWEEPS)
    r.add_argument("--model", required=True)
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--cap-usd", type=float, default=10.0)
    r.add_argument("--workers", type=int, default=4)
    sub.add_parser("report").add_argument("out", type=Path)
    a = ap.parse_args()
    if a.cmd == "run":
        a.out.mkdir(parents=True, exist_ok=True)
        asyncio.run(run(a.split, a.model, a.out, a.cap_usd, a.workers))
    else:
        print(report(a.out))


if __name__ == "__main__":
    main()
