"""Abstention with a precision guarantee: Learn then Test (Angelopoulos, Bates, Candès, Jordan
and Lei, arXiv:2110.01052, Section 3.2, selective classification).

Each rule, and the cheap model above a confidence threshold, answers only when its precision is
certified at least 1 - alpha with probability at least 1 - delta. A threshold is certified when
the exact binomial tail rejects "precision < 1 - alpha" on the calibration points that pass it.
Thresholds are tested in a fixed sequence, highest first, stopping at the first failure, which
controls the family-wise error at delta (their Algorithm 1). A threshold no calibration point
reaches is skipped, not counted as a failure (deviation D1 in docs/conformal-prereg.md says what
that costs). delta is split over the components by Bonferroni. Pure: no I/O.
"""

from collections import defaultdict
from collections.abc import Sequence
from math import comb, inf
from typing import Literal

from pydantic import BaseModel

from rootcause.application.stats import cluster_bootstrap
from rootcause.application.triage import STATES, State

GRID = tuple(round(1 - i / 20, 2) for i in range(21))  # 1.00, 0.95, ..., 0.00, highest first
CHEAP = "cheap"
Point = tuple[str, float, bool]  # (case, score, correct); a rule's score is 1.0 when it fires


def binomial_p(errors: int, n: int, alpha: float) -> float:
    """P(Binomial(n, alpha) <= errors): an exact p-value for "error rate > alpha"."""
    return sum(comb(n, i) * alpha**i * (1 - alpha) ** (n - i) for i in range(errors + 1))


class Level(BaseModel):
    threshold: float
    n: int
    errors: int
    p: float
    certified: bool


class Calibration(BaseModel):
    name: str
    alpha: float
    delta: float  # this component's share
    levels: list[Level]  # in test order, up to and including the first not certified
    threshold: float | None  # lowest certified threshold; None abstains everywhere


def certify(
    name: str, points: Sequence[Point], alpha: float, delta: float, grid: Sequence[float] = (1.0,)
) -> Calibration:
    levels: list[Level] = []
    threshold = None
    for lam in grid:
        hits = [ok for _, score, ok in points if score >= lam]
        if not hits:  # nothing to test here; a stated confidence of 1.0 may never occur
            levels.append(Level(threshold=lam, n=0, errors=0, p=1.0, certified=False))
            continue
        errors = len(hits) - sum(hits)
        p = binomial_p(errors, len(hits), alpha)
        levels.append(Level(threshold=lam, n=len(hits), errors=errors, p=p, certified=p <= delta))
        if p > delta:
            break
        threshold = lam
    return Calibration(name=name, alpha=alpha, delta=delta, levels=levels, threshold=threshold)


def rule_points(rules: Sequence[tuple[str, str, bool]], rule: str) -> list[Point]:
    """From (case, first rule that fired or "abstain", passed)."""
    return [(case, 1.0, ok) for case, r, ok in rules if r == rule]


def calibrate(
    rules: Sequence[tuple[str, str, bool]], cheap: Sequence[Point], alpha: float, delta: float
) -> list[Calibration]:
    """One calibration per rule and one for the cheap model's confidence, delta split evenly."""
    share = delta / (len(STATES) + 1)
    out = [certify(r, rule_points(rules, r), alpha, share) for r in STATES]
    return [*out, certify(CHEAP, cheap, alpha, share, GRID)]


def states(calibrations: Sequence[Calibration]) -> dict[str, State]:
    """`triage.STATES` as the calibration would set it: certified rules answer."""
    certified = {c.name for c in calibrations if c.threshold is not None}
    return {r: "answers" if r in certified else "abstains" for r in STATES}


def accept_at(calibrations: Sequence[Calibration]) -> float:
    """The cheap model's confidence threshold; inf when nothing is certified."""
    t = next(c.threshold for c in calibrations if c.name == CHEAP)
    return inf if t is None else t


Verdict = Literal["held", "violated", "inconclusive", "vacuous"]


class Reading(BaseModel):
    """A frozen calibration read on other data."""

    name: str
    threshold: float | None
    answered: int  # runs it answers
    correct: int
    precision: float | None
    low: float
    high: float
    verdict: Verdict


def read(calibration: Calibration, points: Sequence[Point]) -> Reading:
    """Realized precision with a case-cluster bootstrap interval (repeats of a case are not
    independent), judged as docs/conformal-prereg.md says."""
    t, bar = calibration.threshold, 1 - calibration.alpha
    kept = [(case, ok) for case, score, ok in points if t is not None and score >= t]
    clusters: dict[str, list[bool]] = defaultdict(list)
    for case, ok in kept:
        clusters[case].append(ok)
    correct = sum(ok for _, ok in kept)
    precision = correct / len(kept) if kept else None
    low, high = cluster_bootstrap(list(clusters.values()))
    if precision is None:
        verdict: Verdict = "vacuous"
    elif precision >= bar:
        verdict = "held"
    elif high < bar:
        verdict = "violated"
    else:
        verdict = "inconclusive"
    return Reading(
        name=calibration.name, threshold=t, answered=len(kept), correct=correct,
        precision=precision, low=low, high=high, verdict=verdict,
    )  # fmt: skip


def calibration_markdown(calibrations: Sequence[Calibration]) -> str:
    lines = [
        "| component | threshold tested | n | errors | p | certified |",
        "|---|---|---|---|---|---|",
    ]
    for c in calibrations:
        for lv in c.levels:
            lines.append(
                f"| {c.name} | {lv.threshold:.2f} | {lv.n} | {lv.errors} | {lv.p:.4f} "
                f"| {'yes' if lv.certified else 'skipped, no points' if not lv.n else 'no'} |"
            )
    lines += ["", "| component | answers at | delta share |", "|---|---|---|"]
    lines += [
        f"| {c.name} | {'abstains' if c.threshold is None else f'>= {c.threshold:.2f}'} "
        f"| {c.delta:.4f} |"
        for c in calibrations
    ]
    return "\n".join(lines) + "\n"


def reading_markdown(readings: Sequence[Reading], runs: int, alpha: float) -> str:
    def pct(x: float | None) -> str:
        return f"{x:.1%}" if x is not None else "n/a"

    lines = [
        f"| component | answered of {runs} runs | coverage | precision | 95% interval "
        f"| vs {1 - alpha:.0%} |",
        "|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {r.name} | {r.answered} | {pct(r.answered / runs if runs else None)} "
        f"| {pct(r.precision)} | {pct(r.low)} to {pct(r.high)} | {r.verdict} |"
        for r in readings
    ]
    return "\n".join(lines) + "\n"
