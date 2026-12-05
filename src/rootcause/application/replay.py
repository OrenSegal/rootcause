"""Harness replay: oracle verdicts, scoring, the spend ledger and the cost estimate.

docs/harness-replay.md gives the design. A run is green when the failure did not occur
again and the agent did the task; a harness error (budget cap, crash) counts toward
cost, not toward the pass rate, as in the sweep.
"""

from collections.abc import Sequence
from statistics import mean
from typing import Literal

from pydantic import BaseModel

from rootcause.application.diff import DiffReport, RunRecord
from rootcause.application.mutation import Verdict
from rootcause.domain.replay import ARMS, Arm, ReplayRun


def oracle_verdict(bad_exit: int | None, good_exit: int | None) -> Verdict:
    """The signature must fire on the bad patch (exit 0) and stay quiet on the good one.
    `None` means the check did not run. Only "killed" admits a case."""
    if bad_exit is None or good_exit is None:
        return "not run"
    if bad_exit != 0:
        return "survived"
    if good_exit == 0:
        return "inconclusive"
    return "killed"


def red(run: ReplayRun) -> bool:
    """The failure occurred again."""
    return run.signature_exit == 0


def did_task(run: ReplayRun) -> bool:
    """The case's task check passed. With no task check: the agent changed the tree. A
    red-merge case changes no file; its task check asks whether the agent used `gh`."""
    if run.task_check_exit is not None:
        return run.task_check_exit == 0
    return run.diff_lines > 0


def to_records(runs: Sequence[ReplayRun], arm: Arm) -> list[RunRecord]:
    return [
        RunRecord(
            case=r.case,
            passed=not r.is_error and not red(r) and did_task(r),
            cost=r.cost_usd,
            error=r.is_error,
        )
        for r in runs
        if r.arm == arm
    ]


class ArmCounts(BaseModel):
    arm: Arm
    runs: int
    red: int
    green: int
    no_task: int
    errors: int


def counts(runs: Sequence[ReplayRun]) -> list[ArmCounts]:
    """Raw counts per arm. `red` includes error runs whose tree still shows the failure;
    `green` is a scored pass (no recurrence, task done, no error)."""
    out = []
    for arm in ARMS:
        rs = [r for r in runs if r.arm == arm]
        out.append(
            ArmCounts(
                arm=arm,
                runs=len(rs),
                red=sum(red(r) for r in rs),
                green=sum(not r.is_error and not red(r) and did_task(r) for r in rs),
                no_task=sum(not red(r) and not did_task(r) for r in rs),
                errors=sum(r.is_error for r in rs),
            )
        )
    return out


# --- spend ledger ---------------------------------------------------------------------


class LedgerEntry(BaseModel):
    run_id: str
    cost_usd: float | None = None
    done: bool = False


def may_call(
    entries: Sequence[LedgerEntry], *, max_calls: int, max_usd: float, cap_usd: float
) -> bool:
    """True when one more call stays inside both limits, even if it spends its whole cap.
    A started call with no reported cost counts at its cap."""
    spent = sum(cap_usd if e.cost_usd is None else e.cost_usd for e in entries)
    return len(entries) < max_calls and spent + cap_usd <= max_usd


# --- cost --------------------------------------------------------------------------------


class CostSummary(BaseModel):
    runs: int
    total_usd: float
    mean_usd: float
    max_usd: float
    mean_min: float
    max_min: float


def cost_summary(runs: Sequence[ReplayRun]) -> CostSummary:
    costs = [r.cost_usd for r in runs if r.cost_usd is not None]
    mins = [r.duration_s / 60 for r in runs if r.duration_s is not None]
    if not costs or not mins:
        raise ValueError("no run reported cost and duration")
    return CostSummary(
        runs=len(runs),
        total_usd=sum(costs),
        mean_usd=mean(costs),
        max_usd=max(costs),
        mean_min=mean(mins),
        max_min=max(mins),
    )


def estimate(
    *, runs: int, usd_per_run: float, min_per_run: float, parallel: int
) -> tuple[float, float]:
    """(USD, hours) for a plan of `runs` runs, `parallel` at a time."""
    return runs * usd_per_run, runs * min_per_run / parallel / 60


# --- the pre-registered decision (docs/harness-replay.md, section 5) -------------------

RuleVerdict = Literal["keep", "unproven"]


class RuleCheck(BaseModel):
    name: str
    ok: bool
    detail: str


class RuleDecision(BaseModel):
    rule: str
    verdict: RuleVerdict
    checks: list[RuleCheck]


def reproduced(runs: Sequence[ReplayRun]) -> set[str]:
    """Cases where the off arm showed the failure at least once (the baseline filter)."""
    return {r.case for r in runs if r.arm == "off" and red(r)}


def decide_rule(
    rule: str, cases: DiffReport | None, controls: DiffReport | None, oracles_killed: bool
) -> RuleDecision:
    """Keep a rule only when (1) off vs rule on its cases is `b_better` (interval above 0
    and sign test p < 0.05), (2) on the controls the full-minus-off interval is not
    completely below 0, and (3) every case's oracle was killed. Anything else: unproven."""
    checks = [
        RuleCheck(
            name="prevents its failure",
            ok=cases is not None and cases.verdict == "b_better",
            detail="no cases"
            if cases is None
            else f"gap {cases.gap:+.1f} ({cases.gap_low:+.1f} to {cases.gap_high:+.1f}), "
            f"sign p={cases.sign_p:.3g}, {cases.cases} cases",
        ),
        RuleCheck(
            name="no detectable harm on controls",
            ok=controls is not None and controls.gap_high >= 0,
            detail="no controls"
            if controls is None
            else f"full minus off {controls.gap:+.1f} ({controls.gap_low:+.1f} to "
            f"{controls.gap_high:+.1f}), {controls.cases} controls",
        ),
        RuleCheck(name="oracle killed every bad patch", ok=oracles_killed, detail=""),
    ]
    verdict: RuleVerdict = "keep" if all(c.ok for c in checks) else "unproven"
    return RuleDecision(rule=rule, verdict=verdict, checks=checks)
