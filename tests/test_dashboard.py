"""The public dashboard keeps the honesty rules in the picture: every rate shows its n and
an interval, no rate is a headline below the readout size, the page is static and
self-contained, and the same ledger gives the same bytes."""

import re
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser

from test_monitor import NOW, SHA

from rootcause.application.dashboard import (
    READOUT_N,
    dashboard_html,
    interval_curve,
    label_state,
    outcome,
)
from rootcause.application.live import summarize
from rootcause.application.monitor import LiveLabel, LiveVerdict, Scored, Stamp, join
from rootcause.domain.scenario import TruthClass

GEN = datetime(2026, 12, 7, 6, 17, tzinfo=UTC)


def verdict(i: int, **kw) -> LiveVerdict:
    base = dict(
        repo=kw.pop("repo", "o/r"), run_id=i, provider=kw.pop("provider", "p"),
        run_url=f"https://github.com/o/r/actions/runs/{i}",
        failed_at=NOW - timedelta(days=i % 40), triaged_at=NOW, outcome="answered",
        truth_class="not_change", cost_usd=0.01,
    )  # fmt: skip
    return LiveVerdict.model_validate(base | kw)


def label(i: int, truth: TruthClass | None = "not_change", **kw) -> LiveLabel:
    return LiveLabel(repo=kw.get("repo", "o/r"), run_id=i, labelled_at=NOW, truth_class=truth,
                     commit=SHA if truth == "change" else None, reason="t")  # fmt: skip


def page_for(rows: list[Scored]) -> str:
    names = sorted({r.verdict.provider for r in rows})
    sums = [summarize(rows, provider=n, now=NOW, draws=200) for n in names]
    return dashboard_html(sums, GEN, rows)


def labelled_rows(n: int, right: int) -> list[Scored]:
    vs = [verdict(i) for i in range(n)]
    labs = [label(i, "not_change" if i < right else "change") for i in range(n)]
    return join(vs, labs)


class Tags(HTMLParser):
    """Counts open and close tags, so a broken nesting shows as a mismatch."""

    VOID = frozenset({"meta", "br", "link", "img", "input", "hr", "path", "rect", "line", "circle",
            "polygon", "polyline"})  # fmt: skip

    def __init__(self) -> None:
        super().__init__()
        self.stack: list[str] = []
        self.errors: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        pass

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"</{tag}> closes {self.stack[-1:] or 'nothing'}")
        else:
            self.stack.pop()


def assert_well_formed(page: str) -> None:
    t = Tags()
    t.feed(page)
    assert not t.errors, t.errors[:3]
    assert not t.stack, t.stack


def test_the_page_is_static_and_self_contained():
    page = page_for(labelled_rows(30, 24))
    assert "<script" not in page and "<link" not in page and "src=" not in page
    assert "@import" not in page and "url(" not in page
    assert "—" not in page  # no em-dash in public copy
    assert "prefers-color-scheme:dark" in page
    assert_well_formed(page)


def test_the_same_ledger_gives_the_same_bytes():
    rows = labelled_rows(40, 30)
    s = summarize(rows, provider="p", now=NOW, draws=200)
    assert page_for(rows) == page_for(rows)
    # The renderer sorts what it draws, so row order does not change the page.
    assert dashboard_html([s], GEN, rows) == dashboard_html([s], GEN, list(reversed(rows)))


def test_an_empty_ledger_says_so_and_renders():
    page = dashboard_html([], GEN, [])
    assert "<strong>0</strong> failed CI runs read" in page and "No verdicts yet" in page
    assert_well_formed(page)


def test_a_provider_with_no_rows_still_renders_empty_frames():
    s = summarize([], provider="p", now=NOW)
    page = dashboard_html([s], GEN)
    assert "No data yet (n = 0)" in page and "n/a (n = 0)" in page
    assert_well_formed(page)


def test_below_the_readout_size_precision_is_not_a_headline():
    page = page_for(labelled_rows(30, 24))
    assert "Not a result yet" in page and f"30 of {READOUT_N} labelled verdicts" in page
    assert "labelled precision <span" not in page
    assert f"shaded: n below {READOUT_N}, not a result yet" in page  # the shaded plot says it too
    # The numbers are still all there, with n and the interval.
    assert "24 of 30" in page and re.search(r"80%, 95% CI \d+% to \d+%, 24 of 30", page)


def test_at_the_readout_size_precision_becomes_the_headline_with_its_interval():
    page = page_for(labelled_rows(READOUT_N, 80))
    m = re.search(r"<strong>80%</strong> labelled precision <span class='ci'>"
                  r"\(95% CI (\d+)% to (\d+)%; 80 of 100\)</span>", page)  # fmt: skip
    assert m and int(m[1]) < 80 < int(m[2])
    assert "Not a result yet" not in page


def test_runs_are_counted_once_across_providers_and_repos_are_listed():
    vs = [verdict(i, provider=p, repo=r) for i in range(3) for p in ("rules", "ladder")
          for r in ("a/x", "b/y")]  # fmt: skip
    page = page_for(join(vs, []))
    assert "<strong>6</strong> real failed CI runs" in page  # 3 runs x 2 repos, not 12 rows
    assert "In 2 repositories" in page and 'href="https://github.com/a/x"' in page


def test_outcome_buckets_partition_the_verdicts():
    rows = join(
        [verdict(1), verdict(2, rung="strong", triggers=["change_without_commit"]),
         verdict(3, outcome="no_answer", truth_class=None),
         verdict(4, outcome="error", truth_class=None)],
        [],
    )  # fmt: skip
    assert [outcome(r) for r in sorted(rows, key=lambda r: r.verdict.run_id)] == [
        "answered", "escalated", "abstained", "unfinished"
    ]  # fmt: skip
    assert "1 answered, 1 answered after escalation, 1 abstained, 1 did not finish (of 4)" in (
        page_for(rows)
    )


def test_label_states_are_shown_not_hidden():
    rows = join(
        [verdict(1), verdict(2), verdict(3), verdict(4, outcome="no_answer", truth_class=None),
         verdict(5)],
        [label(1), label(2, "change"), label(3, None), label(4)],
    )  # fmt: skip
    states = {r.verdict.run_id: label_state(r) for r in rows}
    assert states == {1: "right", 2: "wrong", 3: "dropped", 4: "labelled", 5: "pending"}
    page = page_for(rows)
    assert "1 right, 1 wrong, 1 on abstentions, 1 dropped" in page and "1 waiting" in page


def test_recent_verdicts_link_only_to_github_and_escape_ledger_text():
    rows = join(
        [verdict(1), verdict(2, run_url="javascript:alert(1)"),
         verdict(3, repo="<b>x</b>/y")],
        [],
    )  # fmt: skip
    page = page_for(rows)
    assert 'href="https://github.com/o/r/actions/runs/1"' in page
    assert "javascript:" not in page and "<b>x</b>" not in page and "&lt;b&gt;x" in page


def test_every_chart_has_an_accessible_name_and_a_table_twin():
    page = page_for(labelled_rows(30, 24))
    svgs = re.findall(r"<svg[^>]*>", page)
    assert len(svgs) == 4  # verdicts, spend, coverage, precision
    for tag in svgs:
        ids = re.search(r'aria-labelledby="([^"]+)"', tag)
        assert ids and 'role="img"' in tag
        for i in ids[1].split():
            assert f'id="{i}"' in page
    assert page.count("<summary>Table:") == 4


def test_the_interval_band_narrows_as_n_grows():
    def band_height(k: int, n: int) -> float:
        svg = interval_curve("c", "t", "Rate", [(round(k * j / n), j) for j in range(1, n + 1)])
        pts = re.search(r'<polygon class="band" points="([^"]+)"', svg)
        assert pts
        ys = [float(p.split(",")[1]) for p in pts[1].split()]
        half = len(ys) // 2
        return ys[half] - ys[half - 1]  # lower minus upper at the last n

    assert band_height(8, 10) > band_height(80, 100) > band_height(800, 1000)


def test_a_model_change_shows_as_a_seam_on_the_page():
    def stamped(i: int, model: str) -> LiveVerdict:
        return verdict(i, rung="cheap", stamp=Stamp(models={"cheap": [model]}, rules_hash="r1"))

    rows = join([stamped(i, "haiku-a" if i < 20 else "haiku-b") for i in range(40)],
                [label(i) for i in range(40)])  # fmt: skip
    page = page_for(rows)
    assert "By stamp" in page and "cheap: haiku-b rules r1 brief -" in page
    assert_well_formed(page)
    one = join([stamped(i, "haiku-a") for i in range(40)], [label(i) for i in range(40)])
    assert "By stamp" not in page_for(one)
