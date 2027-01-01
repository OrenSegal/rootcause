"""scripts/support_audit.py on exports small enough to check by hand, and on its own made-up
export, whose repeat rates are planted. No network, no model."""

import csv
import importlib.util
from datetime import datetime, timedelta
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
path = ROOT / "scripts" / "support_audit.py"
spec = importlib.util.spec_from_file_location(path.stem, path)
assert spec and spec.loader
sa = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sa)

D = datetime(2026, 10, 1)
HEADER = ["id", "customer", "opened", "closed", "topic", "handled", "billed"]
MAP = {
    "conversation_id": "id", "customer_id": "customer", "opened_at": "opened",
    "closed_at": "closed", "handled_by": "handled", "billed_resolution": "billed",
}  # fmt: skip


def conv(id_, customer, opened, *, handled="ai", billed="true", topic="refund", open_for=1.0):
    closed = opened + timedelta(hours=open_for)
    return [id_, customer, opened.isoformat(), closed.isoformat(), topic, handled, billed]


def export(tmp_path: Path, rows, header=HEADER) -> Path:
    file = tmp_path / "export.csv"
    with file.open("w", newline="") as f:
        csv.writer(f).writerows([header, *rows])
    return file


def by_hand():
    """Four judged resolutions, each closed at D + 1h. A came back after half a day, B after
    exactly three days on another topic, C after ten days, D never. E was handled by a person.
    F's resolution closes in the export's last week."""
    closed = D + timedelta(hours=1)
    return [
        conv("a1", "A", D),
        conv("a2", "A", closed + timedelta(hours=12), handled="human", billed="false"),
        conv("b1", "B", D),
        conv("b2", "B", closed + timedelta(days=3), handled="human", billed="false", topic="login"),
        conv("c1", "C", D),
        conv("c2", "C", closed + timedelta(days=10), handled="human", billed="false"),
        conv("d1", "D", D),
        conv("e1", "E", D, handled="human", billed="false"),
        conv("e2", "E", closed + timedelta(days=1), handled="human", billed="false"),
        conv("f1", "F", D + timedelta(days=20)),
    ]


def run(tmp_path: Path, rows, header=HEADER, **kwargs):
    return sa.audit(sa.read_export(export(tmp_path, rows, header), MAP), **kwargs)


def test_repeat_contacts_are_counted_per_window(tmp_path: Path):
    a = run(tmp_path, by_hand())
    assert a.resolutions == 5 and a.recent == 1  # f1 is billed, and too recent to judge
    assert {d: (s.hits, s.n) for d, s in a.windows.items()} == {1: (1, 4), 3: (2, 4), 7: (2, 4)}
    assert {d: s.hits for d, s in a.same_topic.items()} == {1: 1, 3: 1, 7: 1}
    assert [(f.resolution.id, f.followup.id) for f in a.sample if f.followup] in (
        [("a1", "a2"), ("b1", "b2")],
        [("b1", "b2"), ("a1", "a2")],
    )


def test_a_conversation_opened_before_the_close_is_not_a_repeat(tmp_path: Path):
    rows = [
        conv("a1", "A", D, open_for=48),
        conv("a2", "A", D + timedelta(hours=5), handled="human", billed="false"),
        conv("b1", "B", D),
        conv("z1", "Z", D + timedelta(days=30), handled="human", billed="false"),
    ]
    assert run(tmp_path, rows).windows[7].hits == 0


def test_without_a_billed_column_the_ai_closed_conversations_are_judged(tmp_path: Path):
    rows = [r[:-1] for r in by_hand()]
    rows[0][5] = "ai_then_human"  # a1 went to a person, so it is not the AI's resolution
    a = run(tmp_path, rows, HEADER[:-1])
    assert not a.has_billed
    assert (a.windows[7].hits, a.windows[7].n) == (1, 3)
    assert "this is not the bill" in sa.report_markdown(a, "export.csv")


def test_cost_per_resolution_that_held(tmp_path: Path):
    a = run(tmp_path, by_hand(), cost=10.0)
    assert a.price == 2.0  # 5 billed resolutions
    assert a.held_price(a.windows[7].rate) == 4.0  # half of the judged ones came back
    assert "$10.00 for 5 resolutions is $2.00 each" in sa.report_markdown(a, "export.csv")


def test_bad_rows_are_counted_and_a_bad_column_is_refused(tmp_path: Path):
    rows = [*by_hand(), ["x1", "X", "yesterday", "", "refund", "ai", "true"]]
    a = run(tmp_path, rows)
    assert a.skipped == {"unreadable time": 1}
    assert "1 rows were left out: unreadable time." in sa.report_markdown(a, "export.csv")
    with pytest.raises(ValueError, match="handled has values 'bot'"):
        run(tmp_path, [*by_hand(), conv("y1", "Y", D, handled="bot")])
    with pytest.raises(ValueError, match="no column customer_id"):
        sa.read_export(export(tmp_path, by_hand()), {**MAP, "customer_id": "customer_id"})


def test_a_small_topic_gets_a_count_and_no_share(tmp_path: Path):
    report = sa.report_markdown(run(tmp_path, by_hand()), "export.csv")
    assert "| refund | 4 | 2 | too few to read | |" in report


def test_the_made_up_export_gives_back_its_planted_rates(tmp_path: Path):
    file = sa.write_example(tmp_path)
    assert file.name == "made-up-export.csv"
    a = sa.audit(sa.read_export(file), cost=3000.0)
    topics = dict(a.topics)
    assert set(topics) == set(sa.PLANTED)
    for topic, planted in sa.PLANTED.items():
        s = topics[topic]
        assert s.n >= 300
        assert s.low <= planted <= s.high, (topic, planted, s)
    assert a.topics[0][0] == "refund"
    assert len(a.sample) == sa.SAMPLE
    assert all(0 <= float(row[2]) <= 7 for row in sa.sample_rows(a))  # 0.0 is minutes later
    again = sa.audit(sa.read_export(file), cost=3000.0)
    assert sa.sample_rows(again) == sa.sample_rows(a)


def test_the_command_writes_the_report_and_the_sample(tmp_path: Path, capsys):
    sa.main(["example", "--out", str(tmp_path)])
    sa.main(["audit", str(tmp_path / sa.EXAMPLE), "--cost", "3000", "--out", str(tmp_path / "r")])
    report = (tmp_path / "r" / "report.md").read_text()
    assert "Source: `made-up-export.csv`" in report
    assert report in capsys.readouterr().out
    with (tmp_path / "r" / "sample.csv").open() as f:
        rows = list(csv.reader(f))
    assert tuple(rows[0]) == sa.SAMPLE_HEADER and len(rows) == sa.SAMPLE + 1
