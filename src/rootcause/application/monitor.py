"""Online evals for CI triage: score live verdicts when the build's own history labels them.

Offline evals grade a frozen benchmark. In production there is no truth at the moment of
the verdict, but the repository supplies one later: the next green run on the same branch
says what the fix changed, and a re-run of the same commit that passes says the failure
was flaky. `adapters/github_actions.label` turns that history into the same labels the
benchmark uses. So the monitor works in two passes over an append-only ledger:

1. Triage a deterministic sample of new failed runs and record each verdict.
2. Later, label the verdicts whose break has since resolved, and drop the ones the
   labelling rules cannot decide (the drop is counted, never hidden).

`report` compares a recent window with the window before it. It alerts on a drop in
labelled precision only when the drop is both large and significant, and it says when the
sample is too small to tell. Leading indicators that need no label (abstention rate, lint
flag rate, cost per verdict) and a stalled labelling backlog alert on their own.
"""

import hashlib
from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta
from math import erf, sqrt
from typing import Literal

from pydantic import BaseModel

from rootcause.application.stats import wilson
from rootcause.domain.scenario import TruthClass

Z_80_POWER = 0.841621
Z_ONE_SIDED_95 = 1.644854

# 1: rows written before 2026-12-09, with no stamp. 2: each verdict carries a `Stamp`.
LEDGER_SCHEMA = 2


class Stamp(BaseModel):
    """What served a verdict, as recorded when it was written: the model ids the provider
    responses reported for each rung that ran (not the configured names), the package
    version and git commit, and hashes of the rules code and the brief."""

    models: dict[str, list[str]] = {}  # rung ("cheap", "strong", or "model") -> model ids
    version: str | None = None
    git_commit: str | None = None
    rules_hash: str | None = None  # sha256 of the rules and ladder source, first 12 hex
    brief_hash: str | None = None  # sha256 of the brief text, None when no brief was used


class RuleFinding(BaseModel):
    """What the first triage rule that fired said, answering or held back. The rule
    lifecycle (application/loop.py) grades it against the label."""

    rule: str
    truth_class: TruthClass
    commit: str | None = None  # the blamed commit, for a change finding


class LiveVerdict(BaseModel):
    """What the triage said about one failed run, at the time it said it."""

    kind: Literal["verdict"] = "verdict"
    repo: str
    run_id: int
    provider: str
    run_url: str = ""
    failed_at: datetime  # when the red run was created
    triaged_at: datetime
    outcome: str  # an `Outcome` value: answered, no_answer, error, ...
    truth_class: TruthClass | None = None  # None when no answer
    commit: str | None = None  # the blamed commit, for a change verdict
    rule: str | None = None  # the rule that fired, for the rules provider
    flags: list[str] = []  # lints that flag the answer (application/lints.py)
    cost_usd: float = 0.0
    # Added for the live ladder (2026-12-05). Rows written before have the defaults.
    rung: str | None = None  # rules, cheap or strong: which ladder rung gave the answer
    triggers: list[str] = []  # why the cheap answer went to the strong rung
    rung_costs: dict[str, float] = {}
    n_commits: int | None = None  # commits under test: the commit-count rule needs it
    head_commit: str | None = None  # the newest commit under test
    # Added 2026-12-09. Old rows read as schema 1 with no stamp; the writer sets both.
    schema_version: int = 1
    stamp: Stamp | None = None
    # Added 2026-12-09 (D6): the first rule's finding, on every provider's verdict. None on
    # older rows and when no rule fired.
    finding: RuleFinding | None = None


class LiveLabel(BaseModel):
    """What the build's later history says about the same run. `truth_class` is None when
    the labelling rules dropped the case; `reason` says why."""

    kind: Literal["label"] = "label"
    repo: str
    run_id: int
    labelled_at: datetime
    truth_class: TruthClass | None
    commit: str | None = None  # full sha of the guilty commit, for a change label
    reason: str


Key = tuple[str, int]


def key(row: LiveVerdict | LiveLabel) -> Key:
    return row.repo, row.run_id


def seam(v: LiveVerdict) -> str:
    """The part of the stamp that changes what the triage says: the models that served the
    rung that answered, and the rules and brief hashes. Version and commit are left out:
    every merge changes the commit, and the rules hash already moves when the rules do."""
    if v.stamp is None:
        return "unstamped"
    s = v.stamp
    models = "+".join(s.models.get(v.rung or "model", [])) or "no model"
    return f"{models} rules {s.rules_hash or '-'} brief {s.brief_hash or '-'}"


def sampled(repo: str, run_id: int, rate: float) -> bool:
    """A deterministic sample: the same run is in or out on every pass, on every machine,
    so re-running the monitor never changes which runs were scored."""
    if rate >= 1:
        return True
    digest = hashlib.sha256(f"{repo}#{run_id}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64 < rate


class Scored(BaseModel):
    verdict: LiveVerdict
    label: LiveLabel | None

    @property
    def answered(self) -> bool:
        return self.verdict.truth_class is not None

    @property
    def labelled(self) -> bool:
        return self.label is not None and self.label.truth_class is not None

    @property
    def correct(self) -> bool | None:
        """None until there is a usable label, and for an abstention."""
        if not self.answered or not self.labelled:
            return None
        assert self.label is not None
        if self.verdict.truth_class != self.label.truth_class:
            return False
        if self.label.truth_class == "change":
            blamed, guilty = self.verdict.commit or "", self.label.commit or ""
            return len(blamed) >= 7 and guilty.startswith(blamed)
        return True


def join(
    verdicts: Iterable[LiveVerdict], labels: Iterable[LiveLabel], provider: str | None = None
) -> list[Scored]:
    """The latest verdict and label per run. A later row for the same run replaces an
    earlier one, so the ledger can stay append-only."""
    by_label = {key(lab): lab for lab in labels}
    latest: dict[tuple[Key, str], LiveVerdict] = {}
    for v in verdicts:
        if provider is None or v.provider == provider:
            latest[(key(v), v.provider)] = v
    return [Scored(verdict=v, label=by_label.get(key(v))) for v in latest.values()]


class Window(BaseModel):
    name: str
    start: datetime
    end: datetime
    verdicts: int
    answered: int
    labelled: int  # answered verdicts with a usable label
    dropped: int  # verdicts whose label the rules could not decide
    pending: int  # verdicts with no label yet
    correct: int
    change_labelled: int
    change_correct: int
    not_change_labelled: int
    not_change_correct: int
    flagged: int
    cost_usd: float

    @property
    def precision(self) -> float | None:
        return self.correct / self.labelled if self.labelled else None

    @property
    def abstain_rate(self) -> float | None:
        return 1 - self.answered / self.verdicts if self.verdicts else None

    @property
    def flag_rate(self) -> float | None:
        return self.flagged / self.answered if self.answered else None

    @property
    def balanced(self) -> float | None:
        """Mean of per-class accuracy over the classes with a label, as the benchmark
        reports it: the classes are unequal, so plain precision flatters the bigger one."""
        rates = [
            c / n
            for c, n in (
                (self.change_correct, self.change_labelled),
                (self.not_change_correct, self.not_change_labelled),
            )
            if n
        ]
        return sum(rates) / len(rates) if rates else None

    def interval(self) -> tuple[float, float]:
        return wilson(self.correct, self.labelled)


def window(name: str, rows: Sequence[Scored], start: datetime, end: datetime) -> Window:
    inside = [s for s in rows if start <= s.verdict.failed_at < end]
    answered = [s for s in inside if s.answered]
    labelled = [s for s in answered if s.labelled]

    def by_class(cls: TruthClass) -> tuple[int, int]:
        group = [s for s in labelled if s.label is not None and s.label.truth_class == cls]
        return len(group), sum(bool(s.correct) for s in group)

    change_n, change_c = by_class("change")
    other_n, other_c = by_class("not_change")
    return Window(
        name=name,
        start=start,
        end=end,
        verdicts=len(inside),
        answered=len(answered),
        labelled=len(labelled),
        dropped=sum(s.label is not None and s.label.truth_class is None for s in inside),
        pending=sum(s.label is None for s in inside),
        correct=sum(bool(s.correct) for s in labelled),
        change_labelled=change_n,
        change_correct=change_c,
        not_change_labelled=other_n,
        not_change_correct=other_c,
        flagged=sum(bool(s.verdict.flags) for s in answered),
        cost_usd=round(sum(s.verdict.cost_usd for s in inside), 6),
    )


def by_stamp(rows: Sequence[Scored], start: datetime, end: datetime) -> list[Window]:
    """One window per rung and stamp seen between `start` and `end`, or none when every
    rung has a single stamp there: a model or rules change then shows as a seam."""
    groups: dict[tuple[str, str], list[Scored]] = {}
    for s in rows:
        if start <= s.verdict.failed_at < end:
            groups.setdefault((s.verdict.rung or "", seam(s.verdict)), []).append(s)
    rungs = [rung for rung, _ in groups]
    if len(rungs) == len(set(rungs)):
        return []
    return [
        window(f"{rung + ': ' if rung else ''}{name}", group, start, end)
        for (rung, name), group in sorted(groups.items())
    ]


def _norm_cdf(z: float) -> float:
    return 0.5 * (1 + erf(z / sqrt(2)))


def drop_p_value(base_ok: int, base_n: int, cur_ok: int, cur_n: int) -> float:
    """One-sided two-proportion z-test that the current rate is below the baseline's.

    A normal approximation: unreliable at small n or rates near 0 or 1. Zero pooled variance
    (every label right, or every one wrong, on both sides) returns 1.0, "no evidence of a
    drop", never an alert; callers gate on a minimum n before trusting it."""
    if not base_n or not cur_n:
        return 1.0
    pooled = (base_ok + cur_ok) / (base_n + cur_n)
    se = sqrt(pooled * (1 - pooled) * (1 / base_n + 1 / cur_n))
    if se == 0:
        return 1.0
    z = (base_ok / base_n - cur_ok / cur_n) / se
    return 1 - _norm_cdf(z)


def detectable_drop(
    rate: float,
    base_n: int,
    cur_n: int,
    *,
    z_alpha: float = Z_ONE_SIDED_95,
    z_power: float = Z_80_POWER,
) -> float | None:
    """The smallest drop from `rate` this many labels detect with 80% power at one-sided
    alpha 0.05 (normal approximation; `z_alpha` and `z_power` are the z-scores for another
    alpha or power). None when either side is empty. At a rate of 0 or 1 the variance is
    floored at 1e-12, so the answer is a near-zero drop that the approximation cannot back."""
    if not base_n or not cur_n:
        return None
    var = rate * (1 - rate) * (1 / base_n + 1 / cur_n)
    return min(1.0, (z_alpha + z_power) * sqrt(max(var, 1e-12)))


class Check(BaseModel):
    name: str
    status: Literal["ok", "alert", "insufficient"]
    detail: str


class MonitorReport(BaseModel):
    provider: str
    now: datetime
    baseline: Window
    current: Window
    checks: list[Check]
    by_stamp: list[Window] = []  # one window per rung and stamp, when a rung has more than one

    @property
    def alerting(self) -> bool:
        return any(c.status == "alert" for c in self.checks)


def _pct(x: float | None) -> str:
    return f"{x:.0%}" if x is not None else "n/a"


def evaluate(
    rows: Sequence[Scored],
    *,
    provider: str,
    now: datetime,
    window_days: int = 7,
    baseline_days: int = 28,
    min_labels: int = 20,
    min_drop: float = 0.10,
    alpha: float = 0.05,
    max_pending_days: int = 14,
    max_pending_share: float = 0.5,
    rate_jump: float = 0.15,
) -> MonitorReport:
    """The checks, each ok, alert, or insufficient. Insufficient is reported, never folded
    into ok: a monitor that cannot see is not a monitor that saw nothing."""
    cur_start = now - timedelta(days=window_days)
    base_start = cur_start - timedelta(days=baseline_days)
    base = window("baseline", rows, base_start, cur_start)
    cur = window("current", rows, cur_start, now)
    checks: list[Check] = []

    # 1. Labelled precision: the only check that measures being right.
    if base.labelled < min_labels or cur.labelled < min_labels:
        checks.append(
            Check(
                name="precision",
                status="insufficient",
                detail=f"labelled verdicts: baseline {base.labelled}, current {cur.labelled}; "
                f"need {min_labels} on each side",
            )
        )
    else:
        p = drop_p_value(base.correct, base.labelled, cur.correct, cur.labelled)
        drop = (base.precision or 0) - (cur.precision or 0)
        mde = detectable_drop(base.precision or 0, base.labelled, cur.labelled)
        alert = p < alpha and drop >= min_drop
        checks.append(
            Check(
                name="precision",
                status="alert" if alert else "ok",
                detail=f"{_pct(base.precision)} -> {_pct(cur.precision)} "
                f"(drop {drop:+.0%}, one-sided p={p:.3f}, detectable drop {_pct(mde)})",
            )
        )

    # 2. Leading indicators: no label needed, so they move first.
    def jump(name: str, before: float | None, after: float | None, n_after: int) -> None:
        if before is None or after is None or n_after < min_labels:
            checks.append(
                Check(name=name, status="insufficient", detail=f"{n_after} verdicts in window")
            )
            return
        status = "alert" if after - before >= rate_jump else "ok"
        checks.append(Check(name=name, status=status, detail=f"{_pct(before)} -> {_pct(after)}"))

    jump("abstain_rate", base.abstain_rate, cur.abstain_rate, cur.verdicts)
    jump("flag_rate", base.flag_rate, cur.flag_rate, cur.answered)

    # 3. Cost per verdict: a model or prompt change that doubles spend is a regression too.
    if base.verdicts and cur.verdicts and base.cost_usd > 0:
        before, after = base.cost_usd / base.verdicts, cur.cost_usd / cur.verdicts
        checks.append(
            Check(
                name="cost_per_verdict",
                status="alert" if after > 2 * before else "ok",
                detail=f"${before:.4f} -> ${after:.4f}",
            )
        )

    # 4. The labeller itself: verdicts old enough to have resolved but still unlabelled.
    stale_cut = now - timedelta(days=max_pending_days)
    old = [s for s in rows if s.verdict.failed_at < stale_cut and s.verdict.failed_at >= base_start]
    stale = sum(s.label is None for s in old)
    if old:
        share = stale / len(old)
        checks.append(
            Check(
                name="label_backlog",
                status="alert" if share > max_pending_share else "ok",
                detail=f"{stale} of {len(old)} verdicts older than {max_pending_days} days "
                "have no label",
            )
        )
    return MonitorReport(
        provider=provider, now=now, baseline=base, current=cur, checks=checks,
        by_stamp=by_stamp(rows, base_start, now),
    )  # fmt: skip


def report_markdown(r: MonitorReport) -> str:
    head = "ALERT" if r.alerting else "ok"
    lines = [
        f"### rootcause monitor: {r.provider} ({head})",
        "",
        "| window | verdicts | answered | labelled | dropped | pending | precision (95% CI) "
        "| balanced | flagged | cost |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for w in (r.baseline, r.current):
        lo, hi = w.interval()
        ci = f"{_pct(w.precision)} ({lo:.0%}-{hi:.0%})" if w.labelled else "n/a"
        lines.append(
            f"| {w.name} {w.start:%Y-%m-%d}..{w.end:%Y-%m-%d} | {w.verdicts} | {w.answered} "
            f"| {w.labelled} | {w.dropped} | {w.pending} | {ci} | {_pct(w.balanced)} "
            f"| {_pct(w.flag_rate)} | ${w.cost_usd:.2f} |"
        )
    lines += ["", "| check | status | detail |", "|---|---|---|"]
    lines += [f"| {c.name} | {c.status} | {c.detail} |" for c in r.checks]
    if r.by_stamp:
        lines += [
            "",
            "More than one stamp in the report span: compare across the seam.",
            "",
            "| rung: stamp | verdicts | abstain rate | labelled | precision (95% CI) |",
            "|---|---|---|---|---|",
        ]
        for w in r.by_stamp:
            lo, hi = w.interval()
            ci = f"{_pct(w.precision)} ({lo:.0%}-{hi:.0%})" if w.labelled else "n/a"
            lines.append(
                f"| {w.name} | {w.verdicts} | {_pct(w.abstain_rate)} | {w.labelled} | {ci} |"
            )
    return "\n".join(lines) + "\n"
