"""Offline-online agreement: how fast does a frozen benchmark stop predicting production?

A benchmark version is frozen once. Its pass rate for a configuration is one number with
one interval. The monitor ledger then labels live verdicts week by week. This module puts
the two side by side, per configuration and per window, and answers three questions:

1. The gap: live accuracy minus the offline pass rate of the version current at the time.
2. Rank agreement: do the configurations keep their offline order live (Kendall tau-b)?
3. The half-life: the time from the freeze until the live rate leaves the offline
   interval. Two estimates. `first_outside` is empirical: the first window whose live
   Wilson interval does not overlap the offline interval. `half_life` is a weighted
   straight-line fit of the gap over time, reported only when its slope is significant;
   it is the time at which the fitted gap reaches the edge of the offline interval.

With too few labelled windows there is no fit, and the report says how many labels per
window and how many windows it needs. It never extrapolates from one or two points.

Live accuracy here counts an abstention as wrong, as the offline pass rate does. It is
not the monitor's precision, which counts answered verdicts only.

Pure: no file reading. adapters/ and composition.py supply the rows.
"""

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timedelta
from math import ceil, sqrt
from typing import Literal

from pydantic import BaseModel

from rootcause.application.flywheel import _same_answer
from rootcause.application.monitor import LiveLabel, LiveReview, LiveVerdict, join, key
from rootcause.application.stats import (
    cluster_bootstrap,
    kendall_tau,
    n_for_rate_gap,
    t_quantile,
    wilson,
)
from rootcause.domain.scenario import TruthClass

LabelSource = Literal["derived", "human"]
Status = Literal["insufficient", "no_drift", "drift"]
MIN_EFFECT = 0.01  # a 100% offline rate with a zero-width interval still needs a threshold


# --- inputs ------------------------------------------------------------------------------


class OfflineScore(BaseModel):
    """One configuration's pass rate on one frozen benchmark version."""

    config: str
    provider: str  # the provider name the monitor ledger records for this configuration
    version: int
    source: str
    cases: int
    runs: int
    passes: int
    rate: float
    ci_low: float  # 95%, cases resampled (stats.cluster_bootstrap)
    ci_high: float


def offline_score(
    config: str, provider: str, version: int, source: str, runs: Mapping[str, Sequence[bool]]
) -> OfflineScore:
    """`runs` maps each case id to the pass or fail of its scored runs (errors left out)."""
    clusters = [list(r) for r in runs.values() if r]
    if not clusters:
        raise ValueError(f"{source}: no scored runs")
    passes = sum(sum(c) for c in clusters)
    total = sum(len(c) for c in clusters)
    lo, hi = cluster_bootstrap(clusters)
    return OfflineScore(
        config=config,
        provider=provider,
        version=version,
        source=source,
        cases=len(clusters),
        runs=total,
        passes=passes,
        rate=passes / total,
        ci_low=lo,
        ci_high=hi,
    )


class LiveOutcome(BaseModel):
    """One live verdict with the best truth the ledger has for it. `correct` is None when
    there is no usable truth: no label yet, a label the rules dropped, or an uncertain
    review."""

    provider: str
    repo: str
    run_id: int
    failed_at: datetime
    correct: bool | None
    source: LabelSource | None


def outcomes(
    verdicts: Iterable[LiveVerdict],
    labels: Iterable[LiveLabel],
    reviews: Iterable[LiveReview] = (),
) -> list[LiveOutcome]:
    """A human review overrides the derived label: "right" keeps it, "wrong" takes the
    reviewer's truth, "uncertain" leaves the run without a truth. The latest review of a
    run wins, as the latest label does in monitor.join."""
    by_review = {key(r): r for r in reviews}
    out = []
    for s in join(verdicts, labels):
        v, lab = s.verdict, s.label
        cls: TruthClass | None = lab.truth_class if lab else None
        commit = lab.commit if lab else None
        source: LabelSource | None = "derived" if cls else None
        review = by_review.get(key(v))
        if review is not None:
            source = "human"
            if review.verdict == "uncertain":
                cls = None
            elif review.verdict == "wrong":
                cls, commit = review.truth_class, review.commit
        correct = None
        if cls is not None:
            correct = _same_answer(v.truth_class, v.commit, cls, commit)
        out.append(
            LiveOutcome(
                provider=v.provider,
                repo=v.repo,
                run_id=v.run_id,
                failed_at=v.failed_at,
                correct=correct,
                source=source if correct is not None else None,
            )
        )
    return out


# --- outputs -----------------------------------------------------------------------------


class WindowRow(BaseModel):
    start: datetime
    end: datetime
    weeks_since_freeze: float  # at the window's midpoint
    labelled: int
    human: int  # of `labelled`, the ones with a human review
    correct: int
    live: float | None
    live_low: float
    live_high: float
    gap: float | None  # live minus offline, as a fraction
    usable: bool  # labelled >= min_labels
    outside: bool  # usable, and the live interval does not overlap the offline interval


class Fit(BaseModel):
    """gap = intercept + slope * weeks since freeze, weighted by labels per window."""

    windows: int
    intercept: float
    slope_per_week: float
    slope_low: float  # 95%, t with windows - 2 df, widened by the overdispersion
    slope_high: float
    dispersion: float  # Pearson chi-square / df; above 1 widens the interval

    @property
    def significant(self) -> bool:
        return self.slope_low > 0 or self.slope_high < 0


class Need(BaseModel):
    """What a half-life estimate needs, at the effect size the half-life is defined at."""

    effect: float  # the gap, as a fraction, that a window must be able to see
    labels_per_window: int
    windows: int
    have_labels: int
    have_windows: int
    labels_per_week: float | None  # observed in this segment; None before the first week
    weeks: int | None  # weeks of monitor data at the observed label rate


class Segment(BaseModel):
    """One configuration against one frozen version, from its freeze until the next one."""

    offline: OfflineScore
    frozen_at: datetime
    until: datetime
    windows: list[WindowRow]
    fit: Fit | None
    first_outside_weeks: float | None  # weeks from the freeze to the first window outside
    half_life_weeks: float | None
    extrapolated: bool  # the half-life lies beyond the last usable window
    status: Status
    need: Need
    detail: str


class RankRow(BaseModel):
    version: int
    start: datetime | None  # None for the whole segment, pooled
    configs: list[str]
    tau: float | None


class AgreementReport(BaseModel):
    now: datetime
    window_days: int
    min_labels: int
    min_windows: int
    verdicts: int  # live verdicts of the configured providers
    labelled: int  # of them, with a usable truth
    human: int
    no_truth: int
    before_freeze: int  # labelled verdicts older than the first freeze, left out
    first_labelled: datetime | None
    last_labelled: datetime | None
    segments: list[Segment]
    ranks: list[RankRow]


# --- the computation ---------------------------------------------------------------------


def _fit(rows: Sequence[WindowRow]) -> Fit | None:
    """Weighted least squares of the gap on time, weight = labels in the window. The
    slope's variance is the binomial one, p(1-p)/Sxx at the pooled rate, widened by the
    Pearson dispersion when the windows scatter more than binomial noise allows."""
    pts = [(r.weeks_since_freeze, r.gap, r.labelled, r.correct) for r in rows if r.usable]
    k = len(pts)
    if k < 3:
        return None
    w = [float(n) for _, _, n, _ in pts]
    sw = sum(w)
    pooled = sum(c for *_, c in pts) / sw
    pooled = min(max(pooled, 0.5 / sw), 1 - 0.5 / sw)
    var = pooled * (1 - pooled)
    t_bar = sum(wi * t for wi, (t, *_) in zip(w, pts, strict=True)) / sw
    y = [g or 0.0 for _, g, _, _ in pts]
    y_bar = sum(wi * yi for wi, yi in zip(w, y, strict=True)) / sw
    sxx = sum(wi * (t - t_bar) ** 2 for wi, (t, *_) in zip(w, pts, strict=True))
    if sxx == 0:
        return None
    sxy = sum(wi * (t - t_bar) * (yi - y_bar) for wi, (t, *_), yi in zip(w, pts, y, strict=True))
    slope = sxy / sxx
    intercept = y_bar - slope * t_bar
    chi2 = sum(
        wi * (yi - intercept - slope * t) ** 2 / var
        for wi, (t, *_), yi in zip(w, pts, y, strict=True)
    )
    dispersion = chi2 / (k - 2)
    se = sqrt(var / sxx * max(1.0, dispersion))
    q = t_quantile(0.975, k - 2)
    return Fit(
        windows=k,
        intercept=intercept,
        slope_per_week=slope,
        slope_low=slope - q * se,
        slope_high=slope + q * se,
        dispersion=dispersion,
    )


def _effect(off: OfflineScore, effect: float | None) -> float:
    """The gap the half-life is defined at: the distance from the offline rate to the
    lower edge of its interval (the upper edge when the lower one is the rate itself)."""
    if effect is not None:
        return effect
    below, above = off.rate - off.ci_low, off.ci_high - off.rate
    return max(MIN_EFFECT, below if below > 0 else above)


def _segment(
    off: OfflineScore,
    rows: Sequence[LiveOutcome],
    frozen_at: datetime,
    until: datetime,
    *,
    window_days: int,
    min_labels: int,
    min_windows: int,
    effect: float | None,
) -> Segment:
    step = timedelta(days=window_days)
    span = max(until - frozen_at, timedelta(0))
    count = ceil(span / step) if span else 0
    windows: list[WindowRow] = []
    for i in range(count):
        start, end = frozen_at + i * step, min(frozen_at + (i + 1) * step, until)
        inside = [o for o in rows if start <= o.failed_at < end and o.correct is not None]
        n, c = len(inside), sum(bool(o.correct) for o in inside)
        lo, hi = wilson(c, n)
        live = c / n if n else None
        usable = n >= min_labels
        windows.append(
            WindowRow(
                start=start,
                end=end,
                weeks_since_freeze=((start - frozen_at) + (end - start) / 2) / timedelta(days=7),
                labelled=n,
                human=sum(o.source == "human" for o in inside),
                correct=c,
                live=live,
                live_low=lo,
                live_high=hi,
                gap=live - off.rate if live is not None else None,
                usable=usable,
                outside=usable and (hi < off.ci_low or lo > off.ci_high),
            )
        )
    usable = [w for w in windows if w.usable]
    first = next((w for w in usable if w.outside), None)
    first_weeks = (first.start - frozen_at) / timedelta(days=7) if first else None

    gap = _effect(off, effect)
    per_window = max(min_labels, n_for_rate_gap(off.rate, gap))
    have = sum(w.labelled for w in windows)
    elapsed = span / timedelta(days=7)
    rate = have / elapsed if elapsed >= 1 else None
    weeks = None
    if rate:
        weeks = max(ceil(min_windows * window_days / 7), ceil(min_windows * per_window / rate))
    need = Need(
        effect=gap,
        labels_per_window=per_window,
        windows=min_windows,
        have_labels=have,
        have_windows=len(usable),
        labels_per_week=rate,
        weeks=weeks,
    )

    fit, half, extrapolated = None, None, False
    if len(usable) < min_windows:
        status: Status = "insufficient"
        detail = (
            f"not enough data: {len(usable)} of {min_windows} windows have "
            f"{min_labels}+ labels ({have} labelled verdicts in all). A half-life at a "
            f"{gap:.1%} gap needs {per_window} labels in each of {min_windows} windows."
        )
        if first_weeks is not None:
            detail += (
                f" One window already lies outside the offline interval, at week {first_weeks:.0f}."
            )
    else:
        fit = _fit(windows)
        if fit is not None and fit.significant:
            edge = off.ci_low - off.rate if fit.slope_per_week < 0 else off.ci_high - off.rate
            crossed = fit.intercept <= edge if edge < 0 else fit.intercept >= edge
            half = 0.0 if crossed else (edge - fit.intercept) / fit.slope_per_week
            extrapolated = half > max(w.weeks_since_freeze for w in usable)
        status = "drift" if half is not None or first_weeks is not None else "no_drift"
        if status == "no_drift":
            assert fit is not None
            detail = (
                f"no drift over {len(usable)} usable windows: slope "
                f"{100 * fit.slope_per_week:+.2f} points/week "
                f"({100 * fit.slope_low:+.2f} to {100 * fit.slope_high:+.2f})."
            )
        else:
            parts = []
            if first_weeks is not None:
                parts.append(f"first window outside the offline interval at week {first_weeks:.0f}")
            if half is not None and fit is not None:
                parts.append(
                    f"fitted half-life {half:.1f} weeks "
                    f"(slope {100 * fit.slope_per_week:+.2f} points/week)"
                    + (", extrapolated" if extrapolated else "")
                )
            detail = "; ".join(parts) + "."
    return Segment(
        offline=off,
        frozen_at=frozen_at,
        until=until,
        windows=windows,
        fit=fit,
        first_outside_weeks=first_weeks,
        half_life_weeks=half,
        extrapolated=extrapolated,
        status=status,
        need=need,
        detail=detail,
    )


def _ranks(segments: Sequence[Segment], min_labels: int) -> list[RankRow]:
    by_version: dict[int, list[Segment]] = defaultdict(list)
    for s in segments:
        by_version[s.offline.version].append(s)
    out: list[RankRow] = []
    for version in sorted(by_version):
        segs = by_version[version]
        if len(segs) < 2:
            continue
        starts = sorted({w.start for s in segs for w in s.windows})
        for start in [None, *starts]:
            names, live, offline = [], [], []
            for s in segs:
                if start is None:
                    n = sum(w.labelled for w in s.windows)
                    rate = sum(w.correct for w in s.windows) / n if n >= min_labels else None
                else:
                    w = next((w for w in s.windows if w.start == start), None)
                    rate = w.live if w is not None and w.usable else None
                if rate is not None:
                    names.append(s.offline.config)
                    live.append(rate)
                    offline.append(s.offline.rate)
            if start is not None and len(names) < 2:
                continue
            tau = kendall_tau(offline, live) if len(names) >= 2 else None
            out.append(RankRow(version=version, start=start, configs=names, tau=tau))
    return out


def evaluate(
    live: Sequence[LiveOutcome],
    offline: Sequence[OfflineScore],
    freezes: Mapping[int, datetime],
    *,
    now: datetime,
    window_days: int = 7,
    min_labels: int = 20,
    min_windows: int = 4,
    effect: float | None = None,
) -> AgreementReport:
    """One segment per offline score: its configuration's live verdicts from the freeze
    of its version until the next version's freeze (or `now`)."""
    if min_windows < 3:
        raise ValueError("a fit with a slope interval needs min_windows >= 3")
    missing = sorted({o.version for o in offline} - set(freezes))
    if missing:
        raise ValueError(f"no freeze date for version(s) {missing}")
    order = sorted(freezes)
    providers = {o.provider for o in offline}
    mine = [o for o in live if o.provider in providers]
    labelled = [o for o in mine if o.correct is not None]
    first_freeze = min(freezes[v] for v in {o.version for o in offline}) if offline else now
    segments = []
    for off in sorted(offline, key=lambda o: (o.version, o.config)):
        start = freezes[off.version]
        later = [freezes[v] for v in order if v > off.version and freezes[v] > start]
        until = min([*later, now])
        rows = [o for o in mine if o.provider == off.provider]
        segments.append(
            _segment(
                off,
                rows,
                start,
                until,
                window_days=window_days,
                min_labels=min_labels,
                min_windows=min_windows,
                effect=effect,
            )
        )
    dates = sorted(o.failed_at for o in labelled)
    return AgreementReport(
        now=now,
        window_days=window_days,
        min_labels=min_labels,
        min_windows=min_windows,
        verdicts=len(mine),
        labelled=len(labelled),
        human=sum(o.source == "human" for o in labelled),
        no_truth=len(mine) - len(labelled),
        before_freeze=sum(o.failed_at < first_freeze for o in labelled),
        first_labelled=dates[0] if dates else None,
        last_labelled=dates[-1] if dates else None,
        segments=segments,
        ranks=_ranks(segments, min_labels),
    )


def _pct(x: float | None) -> str:
    return f"{x:.1%}" if x is not None else "n/a"


def report_markdown(r: AgreementReport) -> str:
    span = (
        f"{r.first_labelled:%Y-%m-%d} to {r.last_labelled:%Y-%m-%d}"
        if r.first_labelled and r.last_labelled
        else "none"
    )
    lines = [
        "### rootcause agreement: offline pass rate against live accuracy",
        "",
        f"- Live verdicts: {r.verdicts}; with a usable truth: {r.labelled} "
        f"({r.human} human-reviewed); without: {r.no_truth}; before the first freeze: "
        f"{r.before_freeze}. Labelled span: {span}.",
        f"- Windows of {r.window_days} days; a window is usable with {r.min_labels}+ labels; "
        f"a fit needs {r.min_windows} usable windows.",
    ]
    for s in r.segments:
        o, n = s.offline, s.need
        lines += [
            "",
            f"#### {o.config} (ledger provider `{o.provider}`) on v{o.version}: {s.status}",
            "",
            f"Offline: {_pct(o.rate)} ({_pct(o.ci_low)} to {_pct(o.ci_high)}), "
            f"{o.passes}/{o.runs} runs over {o.cases} cases, `{o.source}`. "
            f"Frozen {s.frozen_at:%Y-%m-%d}, segment to {s.until:%Y-%m-%d}.",
            "",
            f"**{s.detail}**",
            "",
            f"Need: {n.labels_per_window} labels per window (to see a {n.effect:.1%} gap at "
            f"80% power) in {n.windows} windows; have {n.have_labels} labels and "
            f"{n.have_windows} usable windows."
            + (
                f" At the observed {n.labels_per_week:.1f} labels per week: {n.weeks} weeks."
                if n.weeks is not None
                else " No label rate observed yet."
            ),
        ]
        shown = [w for w in s.windows if w.labelled]
        if shown:
            lines += [
                "",
                "| window | labels (human) | live (95% CI) | offline | gap | outside |",
                "|---|---|---|---|---|---|",
            ]
            for w in shown:
                gap = f"{100 * w.gap:+.1f} pts" if w.gap is not None else "n/a"
                lines.append(
                    f"| {w.start:%Y-%m-%d} | {w.labelled} ({w.human}) | {_pct(w.live)} "
                    f"({_pct(w.live_low)} to {_pct(w.live_high)}) | {_pct(o.rate)} | {gap} "
                    f"| {'yes' if w.outside else ('-' if w.usable else 'too few')} |"
                )
    if r.ranks:
        lines += ["", "| version | window | configs | Kendall tau-b |", "|---|---|---|---|"]
        for k in r.ranks:
            when = f"{k.start:%Y-%m-%d}" if k.start else "all, pooled"
            tau = f"{k.tau:+.2f}" if k.tau is not None else "n/a"
            lines.append(f"| v{k.version} | {when} | {', '.join(k.configs) or '-'} | {tau} |")
    return "\n".join(lines) + "\n"
