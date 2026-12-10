"""Canaries: known-answer cases the monitor triages every day, so a model or harness change
shows the next morning instead of weeks later, when labels arrive.

The cases are dev-split benchmark cases (`docs/monitor-canaries.csv`). A canary row is its
own ledger kind, so live precision, the label checks and the pre-registered readout never
see one.

A result is ranked right > abstained > wrong. A canary fails a run when its result ranks
below what it is expected to give. The check alerts on a canary that met its expectation
on an earlier run and then fails:

- on the rules rung, once: the rules are deterministic, so one flip is a change;
- on a model rung, on its last three runs in a row. One wrong answer is a sample, not a
  change. The committed dev sweep has one Haiku 5.5 run per case with the cite brief, and
  it missed 3 of 51 (results/sweeps/ci-dev-brief-2026-11-23). There are no repeated runs
  to measure flakiness, so 3/51 is a prior for one canary's daily miss rate, not a
  measurement. At that rate, with three model canaries, two misses in a row would raise
  a false alarm in a month with chance 0.25; three in a row, 0.016. A canary pushed down
  to 50% still shows three misses in a row within a week with chance 0.75 and within two
  weeks with chance 0.95 (tests/test_canary.py simulates both).

On the rules provider, a rule set to abstain (`triage.STATES`) still fires and names itself
in the run's note: its canary is right when that rule fired, wrong when another did, and
abstained when none did.

The alert holds until the canary meets its expectation again, or the owner changes the
expectation in the list with the reason. That is the step when a rules change is meant
to flip one.
"""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel

from rootcause.application.monitor import Check

Result = Literal["right", "abstained", "wrong"]
RANK: dict[str, int] = {"wrong": 0, "abstained": 1, "right": 2}
MODEL_STRIKES = 3  # failed runs in a row before a model-rung canary alerts
STALE = timedelta(hours=36)  # a daily pass that skipped its canaries makes the check blind


class CanaryRow(BaseModel):
    """One canary run: what the triage gave on a known-answer case, and what it should give."""

    kind: Literal["canary"] = "canary"
    case_id: str
    provider: str
    ran_at: datetime
    expected: Result
    result: Result
    rung: str | None = None  # the ladder rung that answered; None for a single engine
    deterministic: bool  # the rules gave the result, so one flip is a change
    cost_usd: float = 0.0

    @property
    def met(self) -> bool:
        return RANK[self.result] >= RANK[self.expected]


def failing(runs: Sequence[CanaryRow]) -> bool:
    """`runs` are one canary's runs, oldest first."""
    if not runs:
        return False
    strikes = 1 if runs[-1].deterministic else MODEL_STRIKES
    tail, before = runs[-strikes:], runs[:-strikes]
    return len(tail) == strikes and not any(r.met for r in tail) and any(r.met for r in before)


def check(rows: Sequence[CanaryRow], *, provider: str, now: datetime) -> Check:
    mine = sorted((r for r in rows if r.provider == provider), key=lambda r: r.ran_at)
    if not mine:
        return Check(name="canary", status="insufficient", detail="no canary run yet")
    if now - mine[-1].ran_at > STALE:
        return Check(
            name="canary",
            status="insufficient",
            detail=f"no canary run since {mine[-1].ran_at:%Y-%m-%d %H:%M} UTC",
        )
    by_case: dict[str, list[CanaryRow]] = {}
    for r in mine:
        by_case.setdefault(r.case_id, []).append(r)
    if all(len(runs) < 2 for runs in by_case.values()):
        return Check(
            name="canary", status="insufficient", detail="one run per canary: nothing to compare"
        )
    bad = sorted(case for case, runs in by_case.items() if failing(runs))
    latest = [runs[-1] for runs in by_case.values()]
    met = sum(r.met for r in latest)
    if bad:
        return Check(
            name="canary",
            status="alert",
            detail=f"{len(bad)} canary regressed: {', '.join(bad)}; "
            f"{met} of {len(latest)} met their expectation on the last run",
        )
    return Check(
        name="canary",
        status="ok",
        detail=f"{met} of {len(latest)} met their expectation on the last run",
    )
