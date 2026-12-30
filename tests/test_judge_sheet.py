import csv
import importlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

judge_sheet = importlib.import_module("judge_sheet")

DRAW = ROOT / "audit" / "judge" / "draw.csv"


def test_the_committed_page_does_not_give_a_card_away() -> None:
    page = (ROOT / "audit/judge/page.html").read_text()
    with DRAW.open() as f:
        cards = list(csv.DictReader(f))
    assert len({c["case_id"] for c in cards}) == len(cards) == 40
    assert not judge_sheet.already_drawn() & {c["case_id"] for c in cards}
    for c in cards:
        assert f'<section id="{c["card"]}">' in page
        assert c["case_id"] not in page
    assert "as_recorded" not in page


def test_score_needs_every_card_and_counts_agreement(tmp_path: Path) -> None:
    with DRAW.open() as f:
        cards = list(csv.DictReader(f))
    verdicts = tmp_path / "v.jsonl"
    verdicts.write_text(
        "\n".join(
            json.dumps(
                {
                    "id": c["case_id"],
                    "arm": c["arm"],
                    "findings": [1] if c["arm"] == "planted" else [],
                    "string_check": [],
                }
            )
            for c in cards
        )
    )
    labels = tmp_path / "labels.json"
    given = {c["card"]: "contradicted" if c["arm"] == "planted" else "clean" for c in cards}
    labels.write_text(json.dumps(given))
    out = judge_sheet.score(labels, verdicts)
    assert "contradicted by the person and contradicted by the check: 10" in out
    labels.write_text(json.dumps({k: v for k, v in given.items() if k != "J07"}))
    with pytest.raises(SystemExit, match="J07"):
        judge_sheet.score(labels, verdicts)
