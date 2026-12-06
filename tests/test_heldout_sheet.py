"""The held-out labelling sheet: a fixed draw of 30 test cases, and cards that show the
log excerpt, the commits under test and their files, and nothing that states the label."""

import csv
import importlib.util
import inspect
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HELDOUT = ROOT / "audit" / "heldout"

_spec = importlib.util.spec_from_file_location(
    "heldout_sheet", ROOT / "scripts" / "heldout_sheet.py"
)
assert _spec and _spec.loader
heldout = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(heldout)


def labels() -> list[dict[str, str]]:
    with (ROOT / "benchmarks" / "ci" / "labels.csv").open() as f:
        return list(csv.DictReader(f))


def committed_draw() -> list[dict[str, str]]:
    with (HELDOUT / "draw.csv").open() as f:
        return list(csv.DictReader(f))


def test_the_draw_is_fixed_and_is_30_distinct_held_out_cases():
    ids = heldout.draw(labels())
    assert ids == heldout.draw(labels())
    assert len(ids) == 30 and len(set(ids)) == 30
    split = {r["id"]: r["split"] for r in labels()}
    assert {split[i] for i in ids} == {"test"}


def test_the_draw_cannot_see_the_class():
    """Changing every label field leaves the draw unchanged."""
    blinded = [
        {"id": r["id"], "split": r["split"], "class": "x", "guilty_commit": "x"} for r in labels()
    ]
    assert heldout.draw(blinded) == heldout.draw(labels())


def test_the_committed_files_match_the_draw():
    ids = heldout.draw(labels())
    rows = committed_draw()
    assert [r["case_id"] for r in rows] == ids
    assert {r["seed"] for r in rows} == {str(heldout.SEED)}
    assert [r["card"] for r in rows] == [f"H{i:02d}" for i in range(1, 31)]
    assert (HELDOUT / "sheet.html").read_text() == heldout.sheet(ids)
    with (HELDOUT / "blank.csv").open() as f:
        blank = list(csv.DictReader(f))
    assert [r["card"] for r in blank] == [r["card"] for r in rows]
    assert all(not r["class"] and not r["guilty_commit"] for r in blank)


def test_a_card_is_built_from_the_case_id_alone():
    """card() takes the card number and the case id. It has no access to a labels row,
    so no label field can reach the page."""
    assert list(inspect.signature(heldout.card).parameters) == ["number", "case_id"]
    source = inspect.getsource(heldout.card)
    for forbidden in ("labels.csv", "verdicts", "fix.json", "truth", "run_url", "title"):
        assert forbidden not in source, forbidden


def test_the_sheet_shows_no_case_id_run_link_or_fix():
    page = (HELDOUT / "sheet.html").read_text()
    assert page.count("<section") == 30
    by_id = {r["id"]: r for r in labels()}
    for row in committed_draw():
        case = by_id[row["case_id"]]
        run_id = case["id"].rsplit("-", 1)[1]
        assert case["id"] not in page
        assert run_id not in page
        assert case["run_url"] not in page
    for phrase in ("next green run", "Fix commits", "label_source", "required_evidence"):
        assert phrase not in page


def test_unblind_maps_cards_back_to_case_ids(tmp_path: Path):
    filled = tmp_path / "filled.csv"
    filled.write_text("card,class,guilty_commit,minutes\nH02,change,abc1234567,3\nH01,unsure,,1\n")
    out = heldout.unblind(filled)
    with out.open() as f:
        rows = list(csv.DictReader(f))
    case_of = {r["card"]: r["case_id"] for r in committed_draw()}
    assert [r["case_id"] for r in rows] == [case_of["H02"], case_of["H01"]]
    assert rows[0]["class"] == "change" and rows[0]["guilty_commit"] == "abc1234567"
