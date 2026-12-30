import asyncio
import csv
import importlib
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from rootcause.application.judge import Plant
from rootcause.application.stats import wilson

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

judge_eval = importlib.import_module("judge_eval")


@pytest.fixture(scope="module")
def items() -> list[dict[str, Any]]:
    return judge_eval.number_items()


def test_the_items_are_the_ones_registered(items: list[dict[str, Any]]) -> None:
    planted = [x for x in items if x["arm"] == "planted"]
    whole = {x["id"]: x for x in items if x["arm"] == "as_recorded"}
    assert Counter(x["author"] for x in planted) == {
        "claude-sonnet-5-5": 52,
        "claude-opus-5-5": 65,
    }
    assert len({x["case_key"] for x in planted}) == 70
    assert len(items) == 2 * len(planted)
    for x in planted:
        p, before = x["plant"], whole[x["id"]]
        assert p.kind == "number" and x["shown"] == before["shown"]
        assert before["summary"][p.start :].startswith(p.before)
        assert before["plant"].after == p.before


def test_rows_never_name_a_case(items: list[dict[str, Any]], monkeypatch: Any) -> None:
    async def fake(cmd: list[str], stdin: str) -> str:
        return json.dumps({"structured_output": {"contradictions": []}, "total_cost_usd": 0.01})

    monkeypatch.setattr(judge_eval, "spawn_claude", fake)
    with (ROOT / "audit/judge/draw.csv").open() as f:
        cases = {r["case_id"] for r in csv.DictReader(f)}
    text = json.dumps([asyncio.run(judge_eval.ask("m", x)) for x in items])
    assert not [c for c in cases if c in text]


def test_a_paid_reply_without_a_verdict_counts_toward_the_cap(monkeypatch: Any) -> None:
    async def fake(cmd: list[str], stdin: str) -> str:
        return json.dumps({"is_error": True, "total_cost_usd": 0.02})

    monkeypatch.setattr(judge_eval, "spawn_claude", fake)
    p = Plant("number", "exit 97", "41", "97", 5)
    item = {"id": "k", "arm": "planted", "shown": {"log-1": "exit 41"}, "summary": p.summary}
    row = asyncio.run(judge_eval.ask("m", item | {"plant": p}))
    assert "error" in row and row["cost_usd"] == 0.02


def test_two_answers_that_agree_widen_the_interval() -> None:
    pairs = [[True, True]] * 40 + [[False, False]] * 10
    lo, hi = judge_eval.wider(pairs)
    plain = wilson(80, 100)
    assert lo < plain[0] and hi > plain[1]


def test_the_bar_is_read_on_the_interval_and_not_on_the_rate() -> None:
    assert judge_eval.verdict(0.70, 0.90) == "useful"
    assert judge_eval.verdict(0.69, 0.90) == "inconclusive"
    assert judge_eval.verdict(0.40, 0.70) == "inconclusive"
    assert judge_eval.verdict(0.40, 0.69) == "not useful"


def test_a_net_catch_needs_a_hit_and_a_clean_unbroken_answer(tmp_path: Path) -> None:
    def row(key: str, arm: str, **more: Any) -> str:
        base = {"id": key, "case_key": key, "author": "claude-opus-5-5", "arm": arm}
        return json.dumps(base | more)

    (tmp_path / "m.jsonl").write_text(
        "\n".join(
            [
                row("a", "planted", caught=True),
                row("a", "as_recorded", caught=False),
                row("b", "planted", caught=True),
                row("b", "as_recorded", caught=True),
                row("c", "planted", error="no verdict", cost_usd=0.5),
                row("c", "as_recorded", caught=False),
            ]
        )
    )
    text = judge_eval.report_numbers(tmp_path)
    assert "| m | both | 2 of 3 | 1 of 3, 33.3% |" in text
    assert "1 items without a verdict" in text and "$0.50" in text
