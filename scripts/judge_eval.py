"""Run the prose judge on recorded answers, whole and with one planted error each.

    uv run python scripts/judge_eval.py run dev --model claude-sonnet-5-6 --out DIR
    uv run python scripts/judge_eval.py report DIR
    uv run python scripts/judge_eval.py run numbers --model claude-sonnet-5-6 --out DIR
    uv run python scripts/judge_eval.py report-numbers DIR

`run` calls a model through headless Claude Code and appends one row per item, so a
stopped run picks up where it left off. `report` reads the rows and calls nothing.
Design and decision rules: docs/judge-prereg.md, and docs/judge-numbers-prereg.md for
`numbers`, the follow-up on wrong numbers in two other authors' answers."""

import argparse
import asyncio
import hashlib
import json
import random
import sqlite3
from dataclasses import replace
from pathlib import Path
from typing import Any

from rootcause.adapters.claude_code_completion import CompletionError, spawn_claude
from rootcause.adapters.fixtures import load_case
from rootcause.application import judge
from rootcause.application.stats import cluster_bootstrap, wilson
from rootcause.domain.answers import Diagnosis

ROOT = Path(__file__).resolve().parent.parent
SWEEPS = {"dev": "ci-dev-brief-2026-11-23", "test": "ci-test-2026-11-23"}
AUTHOR = "claude-haiku-5-5"
SEED = 20261230
NUMBER_AUTHORS = ("claude-sonnet-5-5", "claude-opus-5-5")
BAR = 0.70
EXCLUDED = "ci-anyio-"  # printed while the judge was being designed (docs/judge-prereg.md)


def answers(split: str, author: str = AUTHOR) -> list[tuple[str, Diagnosis]]:
    """One recorded answer by this author per case: the first run that answered, in start order."""
    db = sqlite3.connect(ROOT / "results/sweeps" / SWEEPS[split] / "runs.sqlite")
    out: dict[str, Diagnosis] = {}
    for case, payload in db.execute(
        "select scenario_id, payload from runs join events using (run_id)"
        " where kind = 'outcome' and provider like ? order by scenario_id, started_at, run_id",
        (f"%{author}%",),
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


def number_items() -> list[dict[str, Any]]:
    """The follow-up's items: each author's answer with one planted number, beside the same
    answer unbroken. An answer with no number to plant gives no item. Rows carry a key in
    place of the case id, because the blind sheet draws from the same cases."""
    out: list[dict[str, Any]] = []
    for author in NUMBER_AUTHORS:
        for case, answer in answers("test", author):
            shown = judge.records(load_case(ROOT / "benchmarks/ci/test" / case).store, answer)
            rng = random.Random(f"{SEED}:{author}:{case}:number")
            p = judge.plant(answer.summary, shown, "number", rng)
            if p is None:
                continue
            key = hashlib.sha256(f"{SEED}:{case}".encode()).hexdigest()[:10]
            base = {"id": f"{key}:{author}", "case_key": key, "author": author, "shown": shown}
            whole = replace(p, summary=answer.summary, after=p.before)
            out.append(base | {"arm": "as_recorded", "summary": answer.summary, "plant": whole})
            out.append(base | {"arm": "planted", "summary": p.summary, "plant": p})
    return out


async def ask(model: str, item: dict[str, Any]) -> dict[str, Any]:
    cmd = [
        "claude", "-p", "--system-prompt", judge.BRIEF, "--model", model, "--effort", "medium",
        "--tools", "", "--setting-sources", "", "--strict-mcp-config",
        "--json-schema", json.dumps(judge.SCHEMA), "--output-format", "json",
        "--no-session-persistence",
    ]  # fmt: skip
    row: dict[str, Any] = {"id": item["id"], "arm": item["arm"], "model": model}
    row |= {k: item[k] for k in ("case_key", "author") if k in item}
    plant: judge.Plant | None = item.get("plant")
    if plant:
        row |= {"kind": plant.kind, "before": plant.before, "after": plant.after}
    row["string_check"] = judge.string_check(item["summary"], item["shown"])
    reply: dict[str, Any] = {}
    try:
        reply = json.loads(await spawn_claude(cmd, judge.prompt(item["shown"], item["summary"])))
        verdict = judge.Verdict.model_validate(reply["structured_output"])
    except (CompletionError, ValueError, KeyError) as e:
        # A reply without a verdict was still paid for, so it counts toward the cap.
        cost = reply.get("total_cost_usd", 0.0)
        return row | {"error": f"{type(e).__name__}: {e}"[:300], "cost_usd": cost}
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
    everything = number_items() if split == "numbers" else items(split)
    todo = [x for x in everything if (x["id"], x["arm"]) not in done]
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


def verdict(lo: float, hi: float) -> str:
    return "useful" if lo >= BAR else "not useful" if hi < BAR else "inconclusive"


def wider(clusters: list[list[bool]]) -> tuple[float, float]:
    """The wider end of two 95% intervals on each side: Wilson, which ignores that a case
    can hold two answers, and the bootstrap over cases, which does not."""
    hits = [x for c in clusters for x in c]
    a, b = wilson(sum(hits), len(hits)), cluster_bootstrap(clusters)
    return min(a[0], b[0]), max(a[1], b[1])


def report_numbers(out: Path) -> str:
    """Net catches of a planted number, by the rule in docs/judge-numbers-prereg.md."""
    lines = [
        "| judge | answers by | caught | caught, net | 95% interval | by the registered rule |",
        "|---|---|---|---|---|---|",
    ]
    notes = []
    for path in sorted(out.glob("*.jsonl")):
        rows = [json.loads(x) for x in path.read_text().splitlines()]
        kept = {(r["id"], r["arm"]): r for r in rows}  # a retry replaces the failed row
        planted = [r for r in kept.values() if r["arm"] == "planted"]
        for name, authors in [("both", NUMBER_AUTHORS), *((a, (a,)) for a in NUMBER_AUTHORS)]:
            mine = [r for r in planted if r["author"] in authors]
            if not mine:
                continue
            clusters: dict[str, list[bool]] = {}
            for r in mine:
                whole = kept.get((r["id"], "as_recorded"), {})
                net = bool(r.get("caught")) and not whole.get("caught")
                clusters.setdefault(r["case_key"], []).append(net)
            hits = [x for c in clusters.values() for x in c]
            lo, hi = wider(list(clusters.values()))
            lines.append(
                f"| {path.stem} | {name} | {sum(bool(r.get('caught')) for r in mine)} of"
                f" {len(mine)} | {sum(hits)} of {len(hits)}, {sum(hits) / len(hits):.1%} |"
                f" {lo:.1%} to {hi:.1%} |"
                f" {verdict(lo, hi) if name == 'both' else 'not read'} |"
            )
        whole = [r for r in kept.values() if r["arm"] == "as_recorded"]
        unasked = {r["id"] for r in planted} ^ {r["id"] for r in whole}
        no_verdict = sum("error" in r for r in kept.values())
        notes += [
            f"- {path.stem}: {len({r['case_key'] for r in planted})} cases; the planted words"
            f" were already flagged in {sum(bool(r.get('caught')) for r in whole)} of"
            f" {len(whole)} unbroken answers.",
            f"- {path.stem}: {no_verdict} items without a verdict; {len(unasked)} answers with"
            f" only one of their two items asked;"
            f" {sum(r.get('ungrounded', 0) for r in kept.values())} findings dropped as"
            f" ungrounded.",
            f"- {path.stem}: ${sum(r.get('cost_usd', 0.0) for r in rows):.2f} at list price"
            f" over {len(rows)} calls.",
        ]
    return "\n".join([*lines, "", *notes, ""])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("split", choices=[*SWEEPS, "numbers"])
    r.add_argument("--model", required=True)
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--cap-usd", type=float, default=10.0)
    r.add_argument("--workers", type=int, default=4)
    sub.add_parser("report").add_argument("out", type=Path)
    sub.add_parser("report-numbers").add_argument("out", type=Path)
    a = ap.parse_args()
    if a.cmd == "run":
        a.out.mkdir(parents=True, exist_ok=True)
        asyncio.run(run(a.split, a.model, a.out, a.cap_usd, a.workers))
    else:
        print(report_numbers(a.out) if a.cmd == "report-numbers" else report(a.out))


if __name__ == "__main__":
    main()
