"""All-time live numbers for one provider, for the dashboard and the pre-registered live
readings (docs/monitor-live-prereg.md). Every number carries its n and an interval.

- precision: correct / labelled answered verdicts, Wilson interval.
- coverage: answered / verdicts, Wilson interval.
- abstention: verdicts with no answer / verdicts, Wilson interval.
- cost per correct verdict: spend on labelled verdicts / correct labelled verdicts,
  interval from a seeded bootstrap over labelled verdicts.
- label backlog: verdicts older than 14 days with no label / verdicts older than 14 days.
- commit-count rule: the leak baseline of the benchmark, scored on the same labelled
  breaks. It says not_change when more than one commit is under test, and blames the
  newest commit otherwise. It needs `n_commits` and `head_commit`, which verdict rows
  carry from 2026-12-05.
"""

import html
import random
from collections.abc import Sequence
from datetime import datetime, timedelta

from pydantic import BaseModel

from rootcause.application.monitor import Scored
from rootcause.application.stats import percentile, sign_test, wilson


class Rate(BaseModel):
    k: int
    n: int
    low: float | None
    high: float | None

    @property
    def value(self) -> float | None:
        return self.k / self.n if self.n else None


def rate(k: int, n: int) -> Rate:
    lo, hi = wilson(k, n) if n else (None, None)
    return Rate(k=k, n=n, low=lo, high=hi)


class Money(BaseModel):
    value: float | None
    low: float | None
    high: float | None
    n: int


class Paired(BaseModel):
    """The provider against the commit-count rule on the labelled breaks both scored."""

    n: int
    provider_correct: int
    rule_correct: int
    provider_better: int  # breaks the provider got right and the rule got wrong
    rule_better: int
    p_value: float | None
    gap_low: float | None  # 95% bootstrap interval of provider minus rule, in points
    gap_high: float | None


class LiveSummary(BaseModel):
    provider: str
    now: datetime
    verdicts: int
    precision: Rate
    coverage: Rate
    abstention: Rate
    cost_per_correct: Money
    backlog: Rate
    spend_usd: float
    rungs: dict[str, int]
    rule: Paired


def commit_count_correct(s: Scored) -> bool | None:
    """The commit-count rule on a labelled break, or None without the data or label."""
    v, lab = s.verdict, s.label
    if lab is None or lab.truth_class is None or v.n_commits is None:
        return None
    if v.n_commits > 1:
        return lab.truth_class == "not_change"
    if lab.truth_class != "change":
        return False
    head = v.head_commit or ""
    return len(head) >= 7 and (lab.commit or "").startswith(head)


def _bootstrap_ratio(
    pairs: Sequence[tuple[float, bool]], draws: int, seed: int
) -> tuple[float | None, float | None]:
    if not pairs:
        return None, None
    rng = random.Random(seed)
    values = []
    for _ in range(draws):
        sample = [pairs[rng.randrange(len(pairs))] for _ in pairs]
        correct = sum(ok for _, ok in sample)
        if correct:
            values.append(sum(c for c, _ in sample) / correct)
    if len(values) < draws // 2:
        return None, None
    return percentile(values, 2.5), percentile(values, 97.5)


def _bootstrap_gap(
    diffs: Sequence[float], draws: int, seed: int
) -> tuple[float | None, float | None]:
    if not diffs:
        return None, None
    rng = random.Random(seed)
    means = []
    for _ in range(draws):
        sample = [diffs[rng.randrange(len(diffs))] for _ in diffs]
        means.append(sum(sample) / len(sample))
    return percentile(means, 2.5), percentile(means, 97.5)


def summarize(
    rows: Sequence[Scored],
    *,
    provider: str,
    now: datetime,
    max_pending_days: int = 14,
    draws: int = 4000,
    seed: int = 0,
) -> LiveSummary:
    mine = [s for s in rows if s.verdict.provider == provider]
    answered = [s for s in mine if s.answered]
    labelled = [s for s in answered if s.labelled]
    correct = [s for s in labelled if s.correct]
    spend_labelled = sum(s.verdict.cost_usd for s in labelled)
    lo, hi = _bootstrap_ratio(
        [(s.verdict.cost_usd, bool(s.correct)) for s in labelled], draws, seed
    )
    old = [s for s in mine if s.verdict.failed_at < now - timedelta(days=max_pending_days)]
    rungs: dict[str, int] = {}
    for s in mine:
        name = s.verdict.rung or ("answered" if s.answered else "abstained")
        rungs[name] = rungs.get(name, 0) + 1
    # Paired with the commit-count rule: every labelled verdict, an abstention counted wrong,
    # so the provider is not rewarded for skipping hard breaks.
    paired = [
        (bool(s.correct), r)
        for s in mine
        if s.labelled and (r := commit_count_correct(s)) is not None
    ]
    diffs = [float(a) - float(b) for a, b in paired]
    better, worse, p = sign_test(diffs) if paired else (0, 0, None)
    g_lo, g_hi = _bootstrap_gap(diffs, draws, seed)
    return LiveSummary(
        provider=provider,
        now=now,
        verdicts=len(mine),
        precision=rate(len(correct), len(labelled)),
        coverage=rate(len(answered), len(mine)),
        abstention=rate(len(mine) - len(answered), len(mine)),
        cost_per_correct=Money(
            value=spend_labelled / len(correct) if correct else None,
            low=lo,
            high=hi,
            n=len(labelled),
        ),
        backlog=rate(sum(s.label is None for s in old), len(old)),
        spend_usd=round(sum(s.verdict.cost_usd for s in mine), 6),
        rungs=dict(sorted(rungs.items())),
        rule=Paired(
            n=len(paired),
            provider_correct=sum(a for a, _ in paired),
            rule_correct=sum(b for _, b in paired),
            provider_better=better,
            rule_better=worse,
            p_value=p,
            gap_low=g_lo,
            gap_high=g_hi,
        ),
    )


def _pct(r: Rate) -> str:
    if r.value is None or r.low is None or r.high is None:
        return f"n/a (n = {r.n})"
    return f"{r.value:.0%} (95% CI {r.low:.0%} to {r.high:.0%}; {r.k} of {r.n})"


def _money(m: Money) -> str:
    if m.value is None:
        return f"n/a (n = {m.n} labelled)"
    ci = f"95% CI ${m.low:.4f} to ${m.high:.4f}" if m.low is not None else "interval n/a"
    return f"${m.value:.4f} ({ci}; n = {m.n} labelled)"


def summary_rows(s: LiveSummary) -> list[tuple[str, str]]:
    r = s.rule
    if r.n:
        gap = (
            f"{r.gap_low:+.0%} to {r.gap_high:+.0%}"
            if r.gap_low is not None and r.gap_high is not None
            else "n/a"
        )
        p = f"{r.p_value:.3f}" if r.p_value is not None else "n/a"
        rule = (
            f"provider {r.provider_correct} of {r.n}, rule {r.rule_correct} of {r.n}; "
            f"provider better on {r.provider_better}, rule better on {r.rule_better}; "
            f"sign test p = {p}; gap 95% CI {gap}"
        )
    else:
        rule = "n/a (n = 0 labelled breaks with a commit count)"
    return [
        ("Labelled precision", _pct(s.precision)),
        ("Coverage (answered)", _pct(s.coverage)),
        ("Abstention", _pct(s.abstention)),
        ("Cost per correct verdict", _money(s.cost_per_correct)),
        ("Label backlog (older than 14 days, no label)", _pct(s.backlog)),
        ("Against the commit-count rule", rule),
        ("Verdicts", str(s.verdicts)),
        ("Spend", f"${s.spend_usd:.4f}"),
        ("Rungs", ", ".join(f"{k} {v}" for k, v in s.rungs.items()) or "n/a"),
    ]


def summary_markdown(s: LiveSummary) -> str:
    lines = [f"### Live numbers: {s.provider}", "", "| reading | value |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in summary_rows(s)]
    return "\n".join(lines) + "\n"


def dashboard_html(summaries: Sequence[LiveSummary], generated: datetime) -> str:
    """A static page with no script: one table per provider."""
    parts = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        "<title>rootcause live triage</title>",
        "<style>body{font:15px/1.5 system-ui,sans-serif;max-width:56rem;margin:2rem auto;"
        "padding:0 1rem;color:#1b1b1b}table{border-collapse:collapse;width:100%;margin:1rem 0 "
        "2rem}th,td{text-align:left;padding:.4rem .6rem;border-bottom:1px solid #ddd;"
        "vertical-align:top}th{width:40%}small{color:#555}</style></head><body>",
        "<h1>rootcause: live CI triage</h1>",
        "<p>Verdicts on real failed CI runs, labelled later by the build's own history "
        "(a passing re-run, or the fix's files). Each number shows its n. An interval is "
        "95%. A number with small n is not a result.</p>",
    ]
    if not summaries:
        parts.append("<p>No verdicts yet.</p>")
    for s in summaries:
        parts.append(f"<h2>{html.escape(s.provider)}</h2><table>")
        for k, v in summary_rows(s):
            parts.append(f"<tr><th>{html.escape(k)}</th><td>{html.escape(v)}</td></tr>")
        parts.append("</table>")
    parts.append(
        f"<p><small>Generated {generated:%Y-%m-%d %H:%M} UTC from the append-only ledger. "
        "Definitions: docs/monitor.md. Pre-registered readings: "
        "docs/monitor-live-prereg.md.</small></p></body></html>"
    )
    return "\n".join(parts) + "\n"
