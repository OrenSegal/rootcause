"""The label audit kit: a fixed, stratified draw; a sheet that hides the labels; and a
kappa that is right on cases worked by hand."""

import csv
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sheet, score = _load("audit_sheet"), _load("audit_score")


def labels() -> list[dict[str, str]]:
    with (ROOT / "benchmarks" / "ci" / "labels.csv").open() as f:
        return list(csv.DictReader(f))


def test_the_draw_is_fixed_and_has_ten_cases_per_class_and_split():
    a, b = sheet.draw(labels()), sheet.draw(labels())
    assert [r["id"] for r in a] == [r["id"] for r in b]
    assert len(a) == 40 and len({r["id"] for r in a}) == 40
    for cls in ("change", "not_change"):
        for split in ("dev", "test"):
            assert sum(r["class"] == cls and r["split"] == split for r in a) == 10


def test_the_committed_sheet_matches_the_draw():
    with (ROOT / "audit" / "blank.csv").open() as f:
        committed = [r["case_id"] for r in csv.DictReader(f)]
    assert committed == [r["id"] for r in sheet.draw(labels())]


def test_the_sheet_never_shows_a_label():
    """A card must not depend on any label field: flipping them leaves it unchanged."""
    page = (ROOT / "audit" / "sheet.html").read_text()
    assert page.count("<section") == 40
    for n, row in enumerate(sheet.draw(labels())[:12], 1):
        flipped = {
            **row,
            "class": "not_change" if row["class"] == "change" else "change",
            "guilty_commit": "0000000000",
            "category": "x",
            "label_source": "x",
            "round": "x",
        }
        assert sheet.card(n, row) == sheet.card(n, flipped), row["id"]
        assert sheet.card(n, row) in page


def test_kappa_on_hand_worked_cases():
    assert score.kappa([("a", "a"), ("b", "b")]) == 1.0
    # observed 0.5, expected 0.5: no agreement beyond chance
    assert score.kappa([("a", "a"), ("a", "b"), ("b", "a"), ("b", "b")]) == 0.0
    # 2x2: 20 aa, 5 ab, 10 ba, 15 bb -> po 0.7, pe 0.5 -> 0.4
    pairs = [("a", "a")] * 20 + [("a", "b")] * 5 + [("b", "a")] * 10 + [("b", "b")] * 15
    assert abs((score.kappa(pairs) or 0) - 0.4) < 1e-9
    assert score.kappa([]) is None and score.kappa([("a", "a")]) is None


def test_a_perfect_audit_scores_one_and_unsure_counts_against(tmp_path: Path):
    truth = {r["id"]: r for r in labels()}
    rows = sheet.draw(labels())
    filled = tmp_path / "filled.csv"
    with filled.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["case_id", "class", "guilty_commit", "minutes"])
        for i, r in enumerate(rows):
            t = truth[r["id"]]
            cls = "unsure" if i == 0 else t["class"]
            w.writerow([r["id"], cls, t["guilty_commit"][:10] if cls == "change" else "", "3"])
    out = score.score(filled)
    assert "unsure left out (n = 39) | 1.00" in out
    assert "Raw agreement on class | 39 of 40" in out


def test_confusion_table_source_split_and_median(tmp_path: Path):
    labels_csv = tmp_path / "labels.csv"
    labels_csv.write_text(
        "id,label_source,class,guilty_commit\n"
        "r1,rerun,not_change,\n"
        "r2,rerun,not_change,\n"
        "v1,review,change,abcdef1234\n"
        "u1,rule,change,1234567890\n"
        "u2,rule,not_change,\n"
    )
    filled = tmp_path / "filled.csv"
    filled.write_text(
        "case_id,class,guilty_commit,minutes\n"
        "r1,not_change,,1\n"
        "r2,unsure,,2\n"
        "v1,change,abcdef1234,3\n"
        "u1,change,1234567890,10\n"
        "u2,change,1234567890,\n"
    )
    out = score.score(filled, labels_csv)
    assert "| Median minutes per case | 2.5 |" in out
    assert "| change | 2 | 1 |" in out
    assert "| not_change | 0 | 1 |" in out
    assert "| unsure | 0 | 1 |" in out
    # the benchmark side of rerun is single-class, so raw agreement is the figure there
    assert "| rerun | 2 | 1 of 2 |" in out
    assert "| review | 1 | 1 of 1 | n/a |" in out
    assert "| rule | 2 | 1 of 2 | 0.00 |" in out
