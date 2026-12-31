"""The fine-tune's preflight, on the parts that need no model. The model checks ran for
real on Qwen2.5-0.5B; here each verdict is shown to fail when its number is wrong."""

import json
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "finetune"))

import preflight  # noqa: E402  # ty: ignore[unresolved-import]

END = "<E>"


def row(id: str, cls: str = "change", user: str = "log") -> dict[str, Any]:
    reply = json.dumps({"class": cls, "commit": None})
    return {"id": id, "messages": [{"role": "system", "content": "s"},
                                   {"role": "user", "content": user},
                                   {"role": "assistant", "content": reply}]}  # fmt: skip


def features(r: dict[str, Any], limit: int = 10_000) -> tuple[list[int], list[int]]:
    """One token per character, prompt masked, the first `limit` tokens kept, as TRL does."""
    prompt = "".join(m["content"] for m in r["messages"][:-1])
    reply = preflight.answer(r) + END
    ids = [ord(c) for c in prompt + reply]
    labels = [preflight.MASKED] * len(prompt) + [ord(c) for c in reply]
    return ids[:limit], labels[:limit]


def decode(ids: list[int]) -> str:
    return "".join(map(chr, ids))


def check(rows: list[dict[str, Any]], feats: list[tuple[list[int], list[int]]]) -> list[str]:
    return preflight.check_inputs(rows, feats, decode, END)


def test_whole_inputs_pass_and_are_shown():
    (shown,) = check([row("a")], [features(row("a"))])
    assert "log" in shown and preflight.answer(row("a")) in shown


def test_each_way_an_input_can_be_wrong_is_caught():
    r = row("a", user="x" * 50)
    ids, labels = features(r)
    bugs = {
        "cut answer": (ids[:60], labels[:60]),
        "no end token": (ids[: -len(END)], labels[: -len(END)]),
        "prompt not masked": (ids, ids),
        "cut prompt": (ids[20:], labels[20:]),
    }
    for name, feature in bugs.items():
        with pytest.raises(preflight.PreflightError):
            check([r], [feature])
            pytest.fail(name)
    with pytest.raises(preflight.PreflightError, match="2 rows went in and 1 reach"):
        check([r, row("b")], [features(r)])
    with pytest.raises(preflight.PreflightError, match="b: the loss sees"):
        check([r, row("b", "not_change")], [features(r), features(r)])


def test_long_rows_stop_the_training_unless_dropping_is_asked_for():
    class Tok:
        def apply_chat_template(self, messages, **_):
            return {"input_ids": [0] * sum(len(m["content"]) for m in messages)}

    rows = [row("short"), row("long", user="x" * 500)]
    with pytest.raises(preflight.PreflightError, match="1 of 2 rows"):
        preflight.fit_rows(rows, Tok(), 200, drop=False)
    kept, dropped = preflight.fit_rows(rows, Tok(), 200, drop=True)
    assert [r["id"] for r in kept] == ["short"] and dropped == ["long"]


def test_the_memorized_batch_has_two_different_answers():
    rows = [row("long", user="x" * 99), row("a"), row("b", "not_change")]
    assert {r["id"] for r in preflight.pick_two(rows)} == {"a", "b"}
    with pytest.raises(preflight.PreflightError, match="one class"):
        preflight.pick_two([row("a"), row("b")])


GOOD = {"first": 0.2468, "base": 0.2468, "by_hand": 0.2468, "overfit": 0.0158, "blank": 0.9009}


@pytest.mark.parametrize(
    ("change", "fails"),
    [
        ({}, set()),
        ({"base": 0.3}, {"loss at init equals the base model's"}),
        ({"by_hand": 0.3}, {"loss equals -log p of the answer"}),
        ({"overfit": 0.05}, {"one batch is memorized"}),
        ({"blank": 0.0158}, {"blank inputs score worse"}),
    ],
)
def test_each_model_check_fails_on_its_own_number(change: dict[str, float], fails: set[str]):
    results = preflight.verdicts(**(GOOD | change))
    assert {name for name, ok in results.items() if not ok} == fails


@pytest.mark.parametrize("fold,trained", [(0, 128), (1, 130), (2, 128), (3, 133), (4, 129)])
def test_the_published_folds_trained_on_fewer_rows_than_they_recorded(fold: int, trained: int):
    """Evidence for the correction in finetune/RESULTS.md: the logged epoch at step 5, with
    8 rows to a step, gives the number of rows that reached the trainer."""
    run = json.loads((ROOT / f"finetune/cv/fold{fold}/lora/run.json").read_text())
    (epoch,) = [x["epoch"] for x in run["log"] if x.get("step") == 5]
    assert epoch == pytest.approx(40 / trained, abs=1e-4)
    assert run["train_rows"] > trained
