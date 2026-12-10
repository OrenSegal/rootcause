"""The public live dashboard: one static HTML page with no script and no external request.

The page leads with what a visitor can check in seconds (which runs it read, in which
repositories, what it said) and keeps the honesty rules of docs/monitor.md: every rate
shows its n and a 95% Wilson interval, and no rate becomes a headline before the
pre-registered readout size (docs/monitor-live-prereg.md). Below that size the charts
shade the plot and say "not a result yet" in the picture, not only in the text.

Charts are inline SVG. Hover text comes from SVG <title> elements, and every chart has a
table twin in a <details> element, so no value depends on hover or on colour alone. The
output depends only on the rows, the summaries and `generated`: the same ledger gives the
same bytes.
"""

import html
from collections.abc import Callable, Sequence
from datetime import date, datetime, timedelta
from math import ceil, floor, log10

from rootcause.application.canary import CanaryRow, failing
from rootcause.application.live import LiveSummary, Rate, summary_rows
from rootcause.application.monitor import Scored, by_stamp
from rootcause.application.stats import wilson

READOUT_N = 100  # labelled verdicts at the pre-registered readout (monitor-live-prereg.md)
RECENT = 25  # rows in the recent-verdicts table
MAX_WEEKS = 26  # weeks shown in the weekly charts
MAX_POINTS = 400  # points drawn on a cumulative curve; the table keeps every one
DOCS = "https://github.com/OrenSegal/rootcause/blob/main/docs/"

# Outcome buckets: they partition a provider's verdicts, so they sum to its n.
# (key, label, css class); the classes map to categorical slots 1 to 4 in fixed order.
OUTCOMES = (
    ("answered", "Answered", "s1"),
    ("escalated", "Answered after escalation", "s2"),
    ("abstained", "Abstained", "s3"),
    ("unfinished", "Did not finish", "s4"),
)
_LABEL = {k: name for k, name, _ in OUTCOMES}

W, H = 440, 210  # SVG user units; the SVG scales to its container
ML, MR, MT, MB = 44, 12, 24, 40


def esc(x: object) -> str:
    return html.escape(str(x), quote=True)


def outcome(s: Scored) -> str:
    """One bucket per verdict. Escalated means the strong rung gave the answer."""
    v = s.verdict
    if v.truth_class is not None:
        return "escalated" if v.rung == "strong" else "answered"
    return "abstained" if v.outcome in ("no_answer", "refused") else "unfinished"


def label_state(s: Scored) -> str:
    """pending, dropped (the labelling rules could not decide), right, wrong, or
    labelled (a usable label on an abstention, which precision does not score)."""
    if s.label is None:
        return "pending"
    if s.label.truth_class is None:
        return "dropped"
    if s.correct is None:
        return "labelled"
    return "right" if s.correct else "wrong"


def _pct(x: float) -> str:
    return f"{x:.0%}"


def _interval(k: int, n: int) -> str:
    if not n:
        return "n = 0, no interval"
    lo, hi = wilson(k, n)
    return f"{k / n:.0%}, 95% CI {lo:.0%} to {hi:.0%}, {k} of {n}"


def _nice(m: float) -> float:
    """The smallest 1, 2 or 5 times a power of ten that leaves at most 4 steps to m."""
    if m <= 0:
        return 1.0
    raw = m / 4
    base = 10 ** floor(log10(raw))
    for f in (1, 2, 5, 10):
        if f * base >= raw:
            return f * base
    return 10 * base


def _week(d: datetime) -> date:
    day = d.date()
    return day - timedelta(days=day.weekday())


def _weeks(rows: Sequence[Scored]) -> list[date]:
    """Every week from the first failed run to the last, the newest MAX_WEEKS of them."""
    if not rows:
        return []
    first = min(_week(s.verdict.failed_at) for s in rows)
    last = max(_week(s.verdict.failed_at) for s in rows)
    n = (last - first).days // 7 + 1
    return [first + timedelta(weeks=i) for i in range(n)][-MAX_WEEKS:]


def _rtop(x: float, y: float, w: float, h: float, r: float = 4) -> str:
    """A bar with rounded data-end corners and a square baseline."""
    r = max(0.0, min(r, h, w / 2))
    return (
        f"M{x:.1f},{y + h:.1f}V{y + r:.1f}Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f}"
        f"H{x + w - r:.1f}Q{x + w:.1f},{y:.1f} {x + w:.1f},{y + r:.1f}V{y + h:.1f}Z"
    )


def _svg_open(cid: str, title: str, desc: str) -> str:
    return (
        f'<svg viewBox="0 0 {W} {H}" role="img" aria-labelledby="{cid}-t {cid}-d" '
        f'class="chart"><title id="{cid}-t">{esc(title)}</title>'
        f'<desc id="{cid}-d">{esc(desc)}</desc>'
    )


def _legend(items: Sequence[tuple[str, str]]) -> str:
    keys = "".join(
        f'<li><span class="key {cls}" aria-hidden="true"></span>{esc(name)}</li>'
        for name, cls in items
    )
    return f'<ul class="legend">{keys}</ul>'


def _table(head: Sequence[str], body: Sequence[Sequence[str]], caption: str) -> str:
    """A table twin for a chart, folded away by default. Cells are escaped here."""
    th = "".join(f'<th scope="col">{esc(h)}</th>' for h in head)
    trs = "".join("<tr>" + "".join(f"<td>{esc(c)}</td>" for c in r) + "</tr>" for r in body)
    return (
        f"<details><summary>Table: {esc(caption)}</summary><table class='data'>"
        f"<thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table></details>"
    )


def stacked_weeks(
    cid: str,
    title: str,
    weeks: Sequence[date],
    series: Sequence[tuple[str, str, Sequence[float]]],
    fmt: Callable[[float], str],
) -> str:
    """Weekly columns, stacked in the order of `series`, one y-axis from zero."""
    totals = [sum(vals[i] for _, _, vals in series) for i in range(len(weeks))]
    step = _nice(max(totals, default=0))
    top = step * max(1, ceil(max(totals, default=0) / step))
    pw, ph = W - ML - MR, H - MT - MB
    slot = pw / max(1, len(weeks))
    bw = min(24.0, slot * 0.6)
    parts = [
        _svg_open(
            cid,
            title,
            f"{title}. {len(weeks)} weeks; total {fmt(sum(totals))}. "
            "Values are in the table below.",
        )
    ]
    ticks = [step * i for i in range(round(top / step) + 1)]
    for t in ticks:
        y = MT + ph - t / top * ph
        parts.append(f'<line class="grid" x1="{ML}" x2="{W - MR}" y1="{y:.1f}" y2="{y:.1f}"/>')
        parts.append(f'<text class="tick" x="{ML - 6}" y="{y + 4:.1f}" text-anchor="end">'
                     f"{esc(fmt(t))}</text>")  # fmt: skip
    every = max(1, ceil(len(weeks) / 8))
    for i, wk in enumerate(weeks):
        x = ML + slot * i + (slot - bw) / 2
        if i % every == 0:
            parts.append(f'<text class="tick" x="{x + bw / 2:.1f}" y="{H - 22}" '
                         f'text-anchor="middle">{wk:%b} {wk.day}</text>')  # fmt: skip
        y0 = MT + ph
        drawn = [(name, cls, vals[i]) for name, cls, vals in series if vals[i] > 0]
        for j, (name, cls, v) in enumerate(drawn):
            h = v / top * ph
            y = y0 - h
            tip = f"Week of {wk.isoformat()}: {name} {fmt(v)} of {fmt(totals[i])}"
            last = j == len(drawn) - 1
            shape = (
                f'<path d="{_rtop(x, y, bw, h)}"' if last
                else f'<rect x="{x:.1f}" y="{y:.1f}" width="{bw:.1f}" height="{h:.1f}"'
            )  # fmt: skip
            parts.append(f'<g class="mark"><title>{esc(tip)}</title>{shape} class="{cls}"/></g>')
            y0 = y
    parts.append(f'<line class="axis" x1="{ML}" x2="{W - MR}" y1="{MT + ph}" y2="{MT + ph}"/>')
    parts.append("</svg>")
    return "".join(parts)


def interval_curve(
    cid: str, title: str, what: str, points: Sequence[tuple[int, int]], xlabel: str = "n"
) -> str:
    """A running rate against its n, with the 95% Wilson band around it. `points` holds
    the cumulative (k, n) after each verdict, n = 1, 2, ... The plot is shaded where n is
    below READOUT_N: there the rate is a running number, not a result."""
    pw, ph = W - ML - MR, H - MT - MB
    n_max = points[-1][1] if points else 0
    domain = max(n_max, 10)

    def x(n: float) -> float:
        return ML + n / domain * pw

    def y(p: float) -> float:
        return MT + (1 - p) * ph

    if points:
        k, n = points[-1]
        lo, hi = wilson(k, n)
        desc = (f"{what}: {_interval(k, n)}. The shaded band is the 95% interval; it narrows "
                "as n grows.")  # fmt: skip
    else:
        desc = f"{what}: no verdicts yet (n = 0). The interval is 0% to 100%."
    parts = [_svg_open(cid, title, desc)]
    wash_end = x(min(READOUT_N, domain))
    parts.append(f'<rect class="wash" x="{ML}" y="{MT}" width="{wash_end - ML:.1f}" '
                 f'height="{ph}"/>')  # fmt: skip
    for p in (0, 0.25, 0.5, 0.75, 1):
        parts.append(
            f'<line class="grid" x1="{ML}" x2="{W - MR}" y1="{y(p):.1f}" y2="{y(p):.1f}"/>'
        )
        parts.append(f'<text class="tick" x="{ML - 6}" y="{y(p) + 4:.1f}" text-anchor="end">'
                     f"{p:.0%}</text>")  # fmt: skip
    xstep = _nice(domain)
    for i in range(int(domain // xstep) + 1):
        n = i * xstep
        parts.append(f'<text class="tick" x="{x(n):.1f}" y="{H - 22}" text-anchor="middle">'
                     f"{n:g}</text>")  # fmt: skip
    parts.append(f'<text class="tick" x="{ML + pw / 2:.1f}" y="{H - 4}" text-anchor="middle">'
                 f"{esc(xlabel)}</text>")  # fmt: skip
    if n_max < READOUT_N:
        parts.append(
            f'<text class="note" x="{ML}" y="{MT - 8}">shaded: n below {READOUT_N}, '
            "not a result yet</text>"
        )
    else:
        parts.append(f'<line class="readout" x1="{x(READOUT_N):.1f}" x2="{x(READOUT_N):.1f}" '
                     f'y1="{MT}" y2="{MT + ph}"/>'
                     f'<text class="note" x="{x(READOUT_N):.1f}" y="{MT - 8}" '
                     f'text-anchor="end">shaded: n below {READOUT_N}, '
                     "not a result</text>")  # fmt: skip
    if not points:
        parts.append(f'<rect class="band" x="{ML}" y="{MT}" width="{pw}" height="{ph}"/>')
        parts.append(f'<text class="empty" x="{ML + pw / 2:.1f}" y="{MT + ph / 2 + 4:.1f}" '
                     f'text-anchor="middle">No data yet (n = 0)</text>')  # fmt: skip
    else:
        stride = max(1, ceil(len(points) / MAX_POINTS))
        shown = list(points[::stride])
        if shown[-1] != points[-1]:
            shown.append(points[-1])
        bands = [(n, *wilson(k, n), k / n) for k, n in shown]
        upper = " ".join(f"{x(n):.1f},{y(hi):.1f}" for n, _, hi, _ in bands)
        lower = " ".join(f"{x(n):.1f},{y(lo):.1f}" for n, lo, _, _ in reversed(bands))
        parts.append(f'<polygon class="band" points="{upper} {lower}"/>')
        line = " ".join(f"{x(n):.1f},{y(p):.1f}" for n, _, _, p in bands)
        parts.append(f'<polyline class="line" points="{line}"/>')
        half = pw / domain / 2 * stride
        for k, n in shown:
            parts.append(
                f'<rect class="hit" x="{x(n) - half:.1f}" y="{MT}" width="{2 * half:.1f}" '
                f'height="{ph}"><title>n = {n}: {esc(_interval(k, n))}</title></rect>'
            )
        k, n = points[-1]
        lo, hi = wilson(k, n)
        ex, ey = x(n), y(k / n)
        parts.append(f'<circle class="dot" cx="{ex:.1f}" cy="{ey:.1f}" r="4"/>')
        anchor, dx = ("end", -8) if ex > ML + pw * 0.6 else ("start", 8)
        ly = ey - 8 if ey > MT + 30 else ey + 16
        parts.append(f'<text class="end" x="{ex + dx:.1f}" y="{ly:.1f}" text-anchor="{anchor}">'
                     f"{k / n:.0%} ({lo:.0%} to {hi:.0%}), n = {n}</text>")  # fmt: skip
    parts.append(f'<line class="axis" x1="{ML}" x2="{W - MR}" y1="{MT + ph}" y2="{MT + ph}"/>')
    parts.append("</svg>")
    return "".join(parts)


def _cumulative(flags: Sequence[bool]) -> list[tuple[int, int]]:
    out, k = [], 0
    for i, ok in enumerate(flags, 1):
        k += ok
        out.append((k, i))
    return out


def _segbar(counts: dict[str, int], total: int) -> str:
    """A thin segmented bar of the outcome buckets; its text twin sits beside it."""
    if not total:
        return '<div class="segbar empty" aria-hidden="true"></div>'
    segs = "".join(
        f'<span class="{cls}" style="width:{counts[k] / total * 100:.2f}%" '
        f'title="{esc(name)}: {counts[k]} of {total}"></span>'
        for k, name, cls in OUTCOMES
        if counts[k]
    )
    return f'<div class="segbar" aria-hidden="true">{segs}</div>'


def _meter(r: Rate) -> str:
    """Precision as a headline only at the readout size; below it, progress toward it."""
    if r.n >= READOUT_N and r.value is not None and r.low is not None and r.high is not None:
        return (
            f'<p class="precision"><strong>{r.value:.0%}</strong> labelled precision '
            f"<span class='ci'>(95% CI {r.low:.0%} to {r.high:.0%}; {r.k} of {r.n})</span></p>"
        )
    fill = r.n / READOUT_N * 100
    return (
        f'<p class="precision"><span class="badge">Not a result yet</span> '
        f"{r.n} of {READOUT_N} labelled verdicts needed before precision is read.</p>"
        f'<div class="meter" role="img" aria-label="{r.n} of {READOUT_N} labelled verdicts">'
        f'<span style="width:{fill:.2f}%"></span></div>'
    )


def _counts(mine: Sequence[Scored]) -> dict[str, int]:
    counts = {k: 0 for k, _, _ in OUTCOMES}
    for s in mine:
        counts[outcome(s)] += 1
    return counts


def _said(counts: dict[str, int], total: int) -> str:
    said = ", ".join(f"{counts[k]} {name.lower()}" for k, name, _ in OUTCOMES if counts[k])
    return f"{said or 'nothing yet'} (of {total})"


def _run_link(s: Scored) -> str:
    v = s.verdict
    if v.run_url.startswith("https://github.com/"):
        return f'<a href="{esc(v.run_url)}">#{v.run_id}</a>'
    return f"#{v.run_id}"


def _verdict_text(s: Scored) -> str:
    v = s.verdict
    o = outcome(s)
    if o in ("answered", "escalated"):
        what = v.truth_class or ""
        if v.commit:
            what += f" {v.commit[:7]}"
        return what + (" (escalated)" if o == "escalated" else "")
    return _LABEL[o].lower() if o == "unfinished" else "abstained"


def _label_text(s: Scored) -> str:
    st = label_state(s)
    if st == "dropped" and s.label is not None:
        return f"dropped: {s.label.reason}"
    if st in ("right", "wrong") and s.label is not None:
        return f"{st}: was {s.label.truth_class}"
    if st == "labelled" and s.label is not None:
        return f"was {s.label.truth_class}"
    return "pending"


def _seams(mine: Sequence[Scored]) -> str:
    """Precision and abstention per rung and stamp, shown only when a rung was served by
    more than one model, rules version or brief: the seam is where to compare."""
    if not mine:
        return ""
    times = [r.verdict.failed_at for r in mine]
    groups = by_stamp(mine, min(times), max(times) + timedelta(seconds=1))
    if not groups:
        return ""
    head = ("rung: stamp", "verdicts", "abstain rate", "labelled", "precision (95% CI)")
    th = "".join(f'<th scope="col">{h}</th>' for h in head)
    trs = []
    for w in groups:
        lo, hi = w.interval()
        prec = f"{_pct(w.precision or 0)} ({lo:.0%} to {hi:.0%})" if w.labelled else "n/a"
        abst = _pct(w.abstain_rate) if w.abstain_rate is not None else "n/a"
        trs.append(f"<tr><td><code>{esc(w.name)}</code></td><td class='num'>{w.verdicts}</td>"
                   f"<td class='num'>{abst}</td><td class='num'>{w.labelled}</td>"
                   f"<td class='num'>{prec}</td></tr>")  # fmt: skip
    return (
        '<figure class="card"><figcaption>By stamp: more than one model, rules version or '
        "brief served a rung. Compare across the seam, not the pooled numbers.</figcaption>"
        f"<table class='data'><thead><tr>{th}</tr></thead><tbody>{''.join(trs)}</tbody>"
        "</table></figure>"
    )


def _provider_section(i: int, s: LiveSummary, mine: Sequence[Scored]) -> str:
    cid = f"p{i}"
    weeks = _weeks(mine)
    by_week: dict[date, list[Scored]] = {}
    for r in mine:
        by_week.setdefault(_week(r.verdict.failed_at), []).append(r)
    series = [
        (name, cls, [float(sum(outcome(r) == k for r in by_week.get(w, []))) for w in weeks])
        for k, name, cls in OUTCOMES
    ]
    present = [(n, c, v) for n, c, v in series if sum(v)]
    spend = [sum(r.verdict.cost_usd for r in by_week.get(w, [])) for w in weeks]

    ordered = sorted(mine, key=lambda r: (r.verdict.failed_at, r.verdict.repo, r.verdict.run_id))
    cov = _cumulative([r.answered for r in ordered])
    lab = sorted(
        (r for r in mine if r.answered and r.labelled and r.label is not None),
        key=lambda r: (r.label.labelled_at if r.label else r.verdict.failed_at, r.verdict.run_id),
    )
    prec = _cumulative([bool(r.correct) for r in lab])
    states = {st: sum(label_state(r) == st for r in mine) for st in
              ("right", "wrong", "labelled", "dropped", "pending")}  # fmt: skip

    def money(v: float) -> str:
        return f"${v:,.2f}" if v >= 0.1 or v == 0 else f"${v:.3f}"

    out = [f'<section class="provider" aria-labelledby="{cid}-h">',
           f'<h2 id="{cid}-h">Provider <code>{esc(s.provider)}</code></h2>']  # fmt: skip
    out.append('<div class="grid2">')
    out.append('<figure class="card"><figcaption>What it said, by week the run failed'
               "</figcaption>")  # fmt: skip
    if weeks:
        out.append(stacked_weeks(f"{cid}-wk", "Verdicts by week", weeks, present or series[:1],
                                 lambda v: f"{v:g}"))  # fmt: skip
        out.append(_legend([(n, c) for n, c, _ in present]))
        out.append(_table(["week of"] + [n for n, _, _ in present],
                          [[w.isoformat()] + [f"{v[j]:g}" for _, _, v in present]
                           for j, w in enumerate(weeks)], "verdicts by week"))  # fmt: skip
    else:
        out.append('<p class="empty-note">No verdicts yet.</p>')
    out.append("</figure>")
    out.append('<figure class="card"><figcaption>Spend, by week the run failed</figcaption>')
    if weeks and s.spend_usd > 0:
        out.append(stacked_weeks(f"{cid}-sp", "Spend by week", weeks,
                                 [("Spend", "s1", spend)], money))  # fmt: skip
        out.append(f'<p class="sub">{money(s.spend_usd)} in all, over {s.verdicts} verdicts. '
                   "Spend is an exact sum, so it has no interval.</p>")  # fmt: skip
        out.append(_table(["week of", "spend (USD)"],
                          [[w.isoformat(), f"{v:.4f}"] for w, v in zip(weeks, spend, strict=True)],
                          "spend by week"))  # fmt: skip
    else:
        out.append(f'<p class="empty-note">$0.00 in all, over {s.verdicts} verdicts.</p>')
    out.append("</figure>")
    out.append('<figure class="card"><figcaption>Coverage: share of verdicts with an answer'
               "</figcaption>")  # fmt: skip
    out.append(
        interval_curve(f"{cid}-cov", "Coverage as n grows", "Coverage", cov, "n, verdicts so far")
    )
    out.append(_table(["n", "answered", "rate", "95% CI"],
                      [[str(n), str(k), _pct(k / n), "{:.0%} to {:.0%}".format(*wilson(k, n))]
                       for k, n in cov], "coverage as n grows"))  # fmt: skip
    out.append("</figure>")
    out.append('<figure class="card"><figcaption>Labelled precision: share of scored answers '
               "that were right</figcaption>")  # fmt: skip
    out.append(interval_curve(f"{cid}-prec", "Labelled precision as n grows",
                              "Labelled precision", prec,
                              "n, labelled answers so far"))  # fmt: skip
    out.append(
        f'<p class="sub">Labels so far: {states["right"]} right, {states["wrong"]} wrong, '
        f"{states['labelled']} on abstentions, {states['dropped']} dropped because the "
        f"labelling rules could not decide, {states['pending']} waiting for the branch to "
        "go green.</p>"
    )
    out.append(_table(["n", "right", "rate", "95% CI"],
                      [[str(n), str(k), _pct(k / n), "{:.0%} to {:.0%}".format(*wilson(k, n))]
                       for k, n in prec], "labelled precision as n grows"))  # fmt: skip
    out.append("</figure></div>")
    out.append(_seams(mine))
    out.append("<details><summary>Every number for this provider</summary>"
               '<table class="data">')  # fmt: skip
    for k, v in summary_rows(s):
        out.append(f'<tr><th scope="row">{esc(k)}</th><td>{esc(v)}</td></tr>')
    out.append("</table></details></section>")
    return "\n".join(out)


def _overview(rows: Sequence[Scored], summaries: Sequence[LiveSummary]) -> str:
    runs = {(r.verdict.repo, r.verdict.run_id) for r in rows}
    repos = sorted({r.verdict.repo for r in rows})
    first = min((r.verdict.failed_at for r in rows), default=None)
    last = max((r.verdict.failed_at for r in rows), default=None)
    span = f", failed from {first:%b} {first.day} to {last:%b} {last.day}, {last:%Y}" \
        if first and last else ""  # fmt: skip
    shown = repos[:6]
    links = ", ".join(f'<a href="https://github.com/{esc(r)}">{esc(r)}</a>' for r in shown)
    if len(repos) > len(shown):
        links += f" and {len(repos) - len(shown)} more"
    out = ['<section class="overview" aria-label="Overview">']
    out.append(
        f'<p class="hero"><strong>{len(runs)}</strong> real failed CI '
        f"{'run' if len(runs) == 1 else 'runs'} read so far{esc(span)}</p>"
    )
    if repos:
        word = "repository" if len(repos) == 1 else "repositories"
        out.append(f'<p class="repos">In {len(repos)} {word}: {links}</p>')
    else:
        out.append('<p class="repos">No runs read yet. The first daily pass will add them.</p>')
    for s in summaries:
        mine = [r for r in rows if r.verdict.provider == s.provider]
        counts = _counts(mine)
        out.append('<div class="prov-row">')
        out.append(f'<p class="prov-name"><code>{esc(s.provider)}</code></p>')
        out.append(f'<div class="said">{_segbar(counts, len(mine))}'
                   f"<p>Said: {esc(_said(counts, len(mine)))}</p></div>")  # fmt: skip
        out.append(f'<div class="readout-box">{_meter(s.precision)}</div>')
        out.append("</div>")
    if summaries:
        out.append(_legend([(name, cls) for _, name, cls in OUTCOMES]))
    out.append("</section>")
    return "\n".join(out)


def _recent(rows: Sequence[Scored]) -> str:
    latest = sorted(
        rows,
        key=lambda r: (r.verdict.failed_at, r.verdict.repo, r.verdict.run_id, r.verdict.provider),
        reverse=True,
    )[:RECENT]
    if not latest:
        return ""
    body = []
    for r in latest:
        v = r.verdict
        body.append(
            "<tr>"
            f"<td class='nw'>{v.failed_at:%Y-%m-%d}</td><td>{esc(v.repo)}</td>"
            f"<td>{_run_link(r)}</td>"
            f"<td><code>{esc(v.provider)}</code></td><td>{esc(_verdict_text(r))}</td>"
            f"<td>{esc(_label_text(r))}</td><td class='num'>${v.cost_usd:.4f}</td>"
            "</tr>"
        )
    return (
        f'<section aria-labelledby="recent-h"><h2 id="recent-h">Recent verdicts</h2>'
        f'<p class="sub">The newest {len(latest)} by the time the run failed. Each run links '
        "to its GitHub Actions page.</p>"
        '<div class="scroll"><table class="data recent"><thead><tr>'
        '<th scope="col">Failed</th><th scope="col">Repository</th><th scope="col">Run</th>'
        '<th scope="col">Provider</th><th scope="col">Verdict</th>'
        '<th scope="col">Label</th><th scope="col">Cost</th>'
        f"</tr></thead><tbody>{''.join(body)}</tbody></table></div></section>"
    )


CSS = """
:root{color-scheme:light;--surface:#fff;--page:#f9f9f9;--ink:#191919;--ink2:#666;
--grid:#e7e7e7;--axis:#c2c2c2;--border:rgba(11,11,11,.10);--wash:rgba(11,11,11,.045);
--s1:#257de0;--s2:#f47230;--s3:#00b894;--s4:#f2a600;--track:#cce3fd;--link:#1b64be}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--surface:#191919;--page:#0b0b0b;
--ink:#efefef;--ink2:#9c9c9c;--grid:#303030;--axis:#474747;--border:rgba(255,255,255,.10);
--wash:rgba(255,255,255,.06);--s1:#338ced;--s2:#e76624;--s3:#00a888;--s4:#d28e05;
--track:rgba(51,140,237,.22);--link:#84b9f3}}
*{box-sizing:border-box}
body{font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;margin:0;background:var(--page);
color:var(--ink)}
main{max-width:64rem;margin:0 auto;padding:2rem 1rem 3rem}
a{color:var(--link)}
h1{font-size:1.5rem;margin:0 0 .25rem}h2{font-size:1.15rem;margin:2.5rem 0 .75rem}
code{font:13px ui-monospace,SFMono-Regular,Menlo,monospace}
.lede{max-width:44rem;color:var(--ink);margin:.25rem 0 1.5rem}
.sub,figcaption,.legend,.repos,.said p,.precision{color:var(--ink2);font-size:13.5px}
figcaption{font-weight:600;color:var(--ink);margin-bottom:.25rem}
.overview,.card{background:var(--surface);border:1px solid var(--border);border-radius:8px;
padding:1.25rem}
.hero{margin:0;font-size:1.1rem}.hero strong{font-size:3.25rem;font-weight:600;line-height:1;
margin-right:.35rem}
.repos{margin:.5rem 0 1rem}
.prov-row{display:grid;grid-template-columns:minmax(10rem,1fr) 2fr 2fr;gap:1rem;
align-items:center;padding:.75rem 0;border-top:1px solid var(--grid)}
.prov-name{margin:0;overflow-wrap:anywhere}
.said p,.precision{margin:.35rem 0 0}
.segbar,.meter{display:flex;gap:2px;height:8px;border-radius:4px;overflow:hidden;
background:var(--grid)}
.segbar span,.meter span{display:block;height:100%}
.meter{background:var(--track)}.meter span{background:var(--s1);min-width:2px}
.segbar .s1{background:var(--s1)}.segbar .s2{background:var(--s2)}
.segbar .s3{background:var(--s3)}.segbar .s4{background:var(--s4)}
.precision strong{font-size:1.6rem;color:var(--ink);font-weight:600}
.badge{display:inline-block;border:1px solid var(--axis);border-radius:999px;padding:0 .5rem;
font-size:12px;font-weight:600;color:var(--ink);margin-right:.25rem}
.legend{list-style:none;display:flex;flex-wrap:wrap;gap:.25rem 1rem;padding:0;margin:.5rem 0 0}
.key{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:.35rem;
vertical-align:-1px}
.key.s1{background:var(--s1)}.key.s2{background:var(--s2)}.key.s3{background:var(--s3)}
.key.s4{background:var(--s4)}
.grid2{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1rem}
.card{margin:0}
.chart{width:100%;height:auto;display:block;overflow:visible}
.chart text{font:12px system-ui,-apple-system,"Segoe UI",sans-serif;fill:var(--ink2)}
.chart .end,.chart .empty{fill:var(--ink);font-weight:600}
.chart .note{fill:var(--ink2);font-style:italic}
.chart .grid{stroke:var(--grid);stroke-width:1}
.chart .axis{stroke:var(--axis);stroke-width:1}
.chart .readout{stroke:var(--axis);stroke-width:1}
.chart .wash{fill:var(--wash)}
.chart .band{fill:var(--s1);fill-opacity:.14}
.chart .line{fill:none;stroke:var(--s1);stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.chart .dot{fill:var(--s1);stroke:var(--surface);stroke-width:2}
.chart .hit{fill:transparent}.chart .hit:hover{fill:var(--wash)}
.chart .mark path,.chart .mark rect{stroke:var(--surface);stroke-width:2}
.chart .mark:hover{opacity:.8}
.chart .s1{fill:var(--s1)}.chart .s2{fill:var(--s2)}.chart .s3{fill:var(--s3)}
.chart .s4{fill:var(--s4)}
details{margin-top:.75rem;font-size:13.5px}summary{cursor:pointer;color:var(--ink2)}
.scroll{overflow-x:auto}
table.data{border-collapse:collapse;width:100%;margin:.5rem 0;font-size:13.5px;
font-variant-numeric:tabular-nums}
table.data th,table.data td{text-align:left;padding:.35rem .5rem;
border-bottom:1px solid var(--grid);vertical-align:top}
table.data thead th{color:var(--ink2);font-weight:600}
.recent{background:var(--surface)}
.num{text-align:right}.nw{white-space:nowrap}
.empty-note{color:var(--ink2)}
footer{margin-top:2.5rem;color:var(--ink2);font-size:13px}
@media (max-width:48rem){.prov-row,.grid2{grid-template-columns:1fr}}
@media (forced-colors:active){.segbar span,.meter span,.key{forced-color-adjust:none}}
"""


def _canaries(canaries: Sequence[CanaryRow]) -> str:
    """Known-answer cases run each day. Kept apart from the live numbers above."""
    if not canaries:
        return ""
    by: dict[tuple[str, str], list[CanaryRow]] = {}
    for c in sorted(canaries, key=lambda c: (c.provider, c.case_id, c.ran_at)):
        by.setdefault((c.provider, c.case_id), []).append(c)
    head = ("provider", "case", "expected", "last result", "runs", "met", "status")
    th = "".join(f'<th scope="col">{h}</th>' for h in head)
    trs = []
    for (prov, case), runs in by.items():
        last = runs[-1]
        state = "regressed" if failing(runs) else "ok" if last.met else "below expectation"
        trs.append(f"<tr><td><code>{esc(prov)}</code></td><td><code>{esc(case)}</code></td>"
                   f"<td>{esc(last.expected)}</td><td>{esc(last.result)}</td>"
                   f"<td class='num'>{len(runs)}</td>"
                   f"<td class='num'>{sum(r.met for r in runs)}</td>"
                   f"<td>{state}</td></tr>")  # fmt: skip
    return (
        '<section aria-labelledby="canary-h"><h2 id="canary-h">Canaries</h2>'
        '<p class="sub">Known-answer cases from the benchmark\'s dev split, triaged every '
        "day. They catch a model or harness change before labels arrive, and never count "
        "in the numbers above.</p>"
        f"<table class='data'><thead><tr>{th}</tr></thead><tbody>{''.join(trs)}</tbody>"
        "</table></section>"
    )


def dashboard_html(
    summaries: Sequence[LiveSummary],
    generated: datetime,
    rows: Sequence[Scored] = (),
    canaries: Sequence[CanaryRow] = (),
) -> str:
    """The page. `rows` are the joined ledger rows the summaries came from; without them
    the page still shows every summary number, with empty charts."""
    by_provider = {s.provider: [r for r in rows if r.verdict.provider == s.provider]
                   for s in summaries}  # fmt: skip
    parts = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<meta name="color-scheme" content="light dark">',
        "<title>rootcause: live CI triage</title>",
        '<meta name="description" content="Verdicts of the rootcause triage agent on real '
        "failed CI runs, each scored later against the build's own history.\">",
        f"<style>{CSS}</style></head><body><main>",
        "<h1>rootcause: live CI triage</h1>",
        '<p class="lede">rootcause reads the log of a failed CI run and says what broke it: '
        "a code change, and which commit, or something else, such as a flaky test. When it "
        "cannot tell, it says so. This page shows what it said on real failed runs. Each "
        "verdict is scored later, when the build's own history shows the fix.</p>",
    ]
    if not summaries:
        parts.append(
            '<section class="overview"><p class="hero"><strong>0</strong> failed CI runs read'
            '</p><p class="repos">No verdicts yet. The first daily pass will add them.</p>'
            "</section>"
        )
    else:
        parts.append(_overview(rows, summaries))
    parts.append(
        '<p class="sub">How to read it: every rate shows its n and a 95% interval. Until '
        f"{READOUT_N} verdicts are labelled, the numbers are running numbers and the charts "
        "shade that region. A wide band means the data cannot tell yet.</p>"
    )
    for i, s in enumerate(summaries):
        parts.append(_provider_section(i, s, by_provider[s.provider]))
    parts.append(_recent(rows))
    parts.append(_canaries(canaries))
    parts.append(
        f"<footer>Generated {generated:%Y-%m-%d %H:%M} UTC from the append-only ledger. "
        f'Definitions: <a href="{DOCS}monitor.md">docs/monitor.md</a>. Pre-registered '
        f'readings: <a href="{DOCS}monitor-live-prereg.md">docs/monitor-live-prereg.md</a>. '
        "Escalated means the cheap model's answer was flagged and the strong model "
        "answered. Did not finish means an error, a step limit or a budget stop.</footer>"
    )
    parts.append("</main></body></html>")
    return "\n".join(p for p in parts if p) + "\n"
