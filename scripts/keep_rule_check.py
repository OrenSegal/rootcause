"""Can the brief loop's keep rule be trusted? Two free checks on committed runs.

    uv run python scripts/keep_rule_check.py

1. Replay. Each altered brief of the 2026-10-15 and 2026-12-05 mutation runs (a rule deleted,
   inverted or given a wrong fact, or the brief cut short) meets the brief it was made from,
   as if a loop had proposed it. These runs are small, so the table also counts the briefs
   `decide` could have kept had they passed every case: it says nothing about the others. The
   one edit known to help, the line that asks for the guilty commit's id, meets the brief
   without it: a good rule keeps it.
2. Simulation. 51 cases are drawn from the held-out Haiku runs with each case's own pass rate,
   to see how often each rule keeps an edit that does nothing, over one round and over 20, and
   how often it keeps a real gain of 12.5 points. Pass rates are the observed 0 to 3 of 3, which
   understates run-to-run noise. Intervals here are normal approximations, for speed.
"""

import random
from math import sqrt
from pathlib import Path
from statistics import mean, stdev

from rootcause.application.brief_loop import MARGIN, Op, Side, decide
from rootcause.application.diff import RunRecord
from rootcause.application.stats import Runs, sign_test
from rootcause.composition import read_results

SWEEPS = Path(__file__).resolve().parent.parent / "results" / "sweeps"
OCTOBER = "litmus-brief-2026-10-15"
# Each mutation run and the unaltered brief it is compared with.
BASELINES = {
    OCTOBER: "models-and-retrieval-2026-10-15:opus-5.5-high",
    **{
        d: f"{d}:baseline"
        for d in (
            "loop-dev-r1-2026-12-05",
            "loop-dev-r2-2026-12-05",
            "loop-scored-old-2026-12-05",
            "loop-scored-new-2026-12-05",
        )
    },
}
# The emptied brief is left out: the API rejects it, so it has no scored run.
WRONG = ["invert-rule-0", "invert-rule-1", "truncate-0", "wrong-fact-0", "wrong-fact-1"]
WITHOUT = "ci-dev-pilot-2026-11-23:haiku-5.5-high"
WITH = "ci-dev-brief-2026-11-23:haiku-5.5-high-cite"
HELD_OUT = "ci-test-2026-11-23:haiku-5.5-high"
CASES, ROUNDS, TRIALS = 51, 20, 2000


def runs(source: str) -> list[RunRecord]:
    return read_results(f"{SWEEPS}/{source}")


def altered(sweep: str) -> list[tuple[str, Op]]:
    """The altered briefs of a run, and what each did to the brief."""
    if sweep == OCTOBER:
        return [(m, "replace") for m in WRONG] + [
            (f"delete-instruction-{i}", "delete") for i in range(6)
        ]
    return [(m, "replace") for m in [*WRONG, "wrong-fact-2"]] + [
        (f"delete-instruction-{i}", "delete") for i in range(7)
    ]


def replay() -> dict[Op, tuple[int, int, int, int]]:
    """Per kind of change: altered briefs, kept by "the pass rate went up", those `decide` would
    keep if they had passed every case, and those it kept."""
    out: dict[Op, tuple[int, int, int, int]] = {"replace": (0, 0, 0, 0), "delete": (0, 0, 0, 0)}
    for sweep, baseline in BASELINES.items():
        current = Side(runs=runs(baseline))
        perfect = Side(runs=[r.model_copy(update={"passed": True}) for r in current.runs])
        for name, op in altered(sweep):
            keep, _, report = decide(op, current, Side(runs=runs(f"{sweep}:{name}")))
            n, up, could, kept = out[op]
            could += decide(op, current, perfect)[0]
            out[op] = (n + 1, up + (report.gap > 0), could, kept + keep)
    return out


def _rates(source: str) -> dict[str, float]:
    by_case: Runs = {}
    for r in runs(source):
        if not r.error:
            by_case.setdefault(r.case, []).append(r.passed)
    return {k: mean(v) for k, v in by_case.items()}


def simulate(a: list[float], b: list[float], repeats: int, seed: int = 0) -> dict[str, float]:
    """How often an edit that moves each case from pass rate a to b is kept, by three rules."""
    rng = random.Random(seed)
    up = better = held = 0
    for _ in range(TRIALS):
        d = []
        for i in rng.choices(range(len(a)), k=CASES):
            before = sum(rng.random() < a[i] for _ in range(repeats))
            after = sum(rng.random() < b[i] for _ in range(repeats))
            d.append((after - before) / repeats)
        gap, half = mean(d), 1.96 * stdev(d) / sqrt(CASES)
        wins, losses, p = sign_test(d)
        up += gap > 0
        better += p < 0.05 and wins > losses and gap - half > 0
        held += 100 * (gap - half) > -MARGIN
    return {"up": up / TRIALS, "better": better / TRIALS, "holds": held / TRIALS}


def main() -> None:
    print("1. Altered briefs, replayed as proposals\n")
    print(
        "| change | briefs | kept by 'the pass rate went up' | the loop's rule could keep "
        "| the loop's rule kept |"
    )
    print("|---|---|---|---|---|")
    table = replay()
    for op, label in (("replace", "rule inverted, wrong or cut"), ("delete", "one rule deleted")):
        print(f"| {label} | {' | '.join(map(str, table[op]))} |")
    print(f"| all | {' | '.join(str(sum(x)) for x in zip(*table.values(), strict=True))} |")
    keep, why, r = decide("add", Side(runs=runs(WITHOUT)), Side(runs=runs(WITH)))
    print(
        f"\nThe known good line, {r.cases} dev cases: {r.gap:+.1f} points "
        f"({r.gap_low:+.1f} to {r.gap_high:+.1f}), {r.b_wins} better, {r.a_wins} worse, "
        f"p = {r.sign_p:.3f}: {'kept' if keep else 'not kept'} ({why}).\n"
    )
    before, after = _rates(HELD_OUT), _rates(f"{HELD_OUT}-cite")
    ids = sorted(before.keys() & after.keys())
    a, b = [before[i] for i in ids], [after[i] for i in ids]
    print(f"2. Simulated rounds on {CASES} cases, {TRIALS} trials each\n")
    print(
        "| runs per case | edit that does nothing: 'went up' keeps it | the loop keeps it "
        f"| ...at least once in {ROUNDS} rounds | real +{100 * (mean(b) - mean(a)):.1f} points: "
        "the loop keeps it | harmless deletion kept | deletion that costs the same kept |"
    )
    print("|---|---|---|---|---|---|---|")
    for repeats in (1, 2, 3):
        null, real, harm = (simulate(x, y, repeats) for x, y in ((b, b), (a, b), (b, a)))
        print(
            f"| {repeats} | {null['up']:.0%} | {null['better']:.1%} "
            f"| {1 - (1 - null['better']) ** ROUNDS:.0%} | {real['better']:.0%} "
            f"| {null['holds']:.0%} | {harm['holds']:.1%} |"
        )


if __name__ == "__main__":
    main()
