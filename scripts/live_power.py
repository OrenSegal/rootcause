"""How many cases a monthly live set holds, and what gap that many can detect.

Two inputs, no model calls:

1. The ledger (default: monitor-ledger/ledger.jsonl, e.g. from `git show
   origin/monitor-ledger:ledger.jsonl`): verdicts and class labels per month, and how many of
   those breaks fall on the test side of the split.
2. The committed CI sweep: per-case differences between the ladder with every rule answering
   and the ladder as the code runs it (every rule held back). That is the largest change a
   flip of `triage.STATES` can make, so its spread stands in for a flip's. The minimum
   detectable effect and the cases a gap needs come from application/stats (mde80,
   n_for_mde), as `rootcause diff` computes them.

Usage: uv run python scripts/live_power.py [LEDGER]   # about 7 minutes (two ladder replays)
"""

import asyncio
import sys
from collections import Counter
from pathlib import Path
from statistics import stdev

from rootcause.adapters import monitor_ledger
from rootcause.application.freeze import month_of, side
from rootcause.application.stats import diffs, mde80, n_for_mde
from rootcause.application.triage import ALL_ANSWER, STATES
from rootcause.composition import DEMO_LADDER, DEMO_SWEEP, ladder_replay

SIZES = (5, 10, 20, 40, 117)


def ledger_rate(path: Path) -> None:
    verdicts, labels = monitor_ledger.read(path)
    broke = {(v.repo, v.run_id): month_of(v.failed_at) for v in verdicts}
    labelled = {(x.repo, x.run_id) for x in labels if x.truth_class is not None}
    months = sorted(set(broke.values()))
    print(f"ledger {path}: {len(broke)} breaks triaged, {len(labelled)} with a class label")
    print(f"repositories: {', '.join(sorted({r for r, _ in broke}))}")
    print("| month | breaks | class labels | on the test side |")
    print("|---|---|---|---|")
    per = Counter(broke.values())
    for m in months:
        keys = [k for k, mm in broke.items() if mm == m and k in labelled]
        test = sum(side(k[0]) == "test" for k in keys)
        print(f"| {m} | {per[m]} | {len(keys)} | {test} |")


async def flip_power() -> None:
    sweep = Path(DEMO_SWEEP)
    held = await ladder_replay(sweep, *DEMO_LADDER, STATES)
    answering = await ladder_replay(sweep, *DEMO_LADDER, ALL_ANSWER)

    def runs(r) -> dict[str, list[bool]]:
        out: dict[str, list[bool]] = {}
        for s in r.replay.steps:
            out.setdefault(s.case, []).append(s.passed)
        return out

    d = diffs(runs(answering), runs(held))
    print(f"\nper-case difference, every rule answering minus every rule held: n = {len(d)},")
    print(f"sd = {stdev(d):.3f}, cases that differ = {sum(x != 0 for x in d)}")
    print("| cases in a test part | MDE80 (points) |")
    print("|---|---|")
    for n in SIZES:
        print(f"| {n} | {mde80(d, n):.1f} |")
    for gap in (0.05, 0.10):
        print(f"cases needed to detect {gap * 100:.0f} points: {n_for_mde(d, gap)}")


if __name__ == "__main__":
    ledger_rate(Path(sys.argv[1] if len(sys.argv) > 1 else "monitor-ledger/ledger.jsonl"))
    asyncio.run(flip_power())
