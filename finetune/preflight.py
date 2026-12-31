"""Does the training itself work? Four checks from Karpathy's recipe
(https://karpathy.github.io/2019/04/25/recipe/), run on the real trainer.

- inputs: decode the exact batches the model gets; every answer must survive whole.
- loss at init: a new LoRA adapter changes nothing, so the first loss must equal the base
  model's, and must equal the answer's mean -log p computed here from the logits.
- one batch: two cases with different answers must be memorized.
- blank inputs: with the user text blanked, the memorized batch must score worse, or the
  model never used its input.

The first check is cheap and runs before every training. `--preflight` on a trainer runs
all four and stops before the training starts. No torch import at module level: the tests
run in the project environment, which has none.
"""

import json
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

MASKED = -100
OVERFIT_LOSS = 0.02
OVERFIT_STEPS = 60
SAME_LOSS = 1e-3
BLANK = "(blank)"


class PreflightError(RuntimeError):
    pass


def answer(row: dict[str, Any]) -> str:
    return row["messages"][-1]["content"]


def split_too_long(
    rows: Sequence[dict[str, Any]], length: Callable[[dict[str, Any]], int], limit: int
) -> tuple[list[dict[str, Any]], list[str]]:
    """The rows that fit, and the ids of those that do not. TRL keeps the first `limit`
    tokens and the answer comes last, so a long row loses its answer and trains nothing."""
    fits = [r for r in rows if length(r) <= limit]
    kept = {id(r) for r in fits}
    return fits, [r["id"] for r in rows if id(r) not in kept]


def fit_rows(
    rows: Sequence[dict[str, Any]], tokenizer: Any, limit: int, *, drop: bool
) -> tuple[list[dict[str, Any]], list[str]]:
    def length(row: dict[str, Any]) -> int:
        out = tokenizer.apply_chat_template(row["messages"], tokenize=True, return_dict=True)
        return len(out["input_ids"])

    fits, long = split_too_long(rows, length, limit)
    if long and not drop:
        raise PreflightError(
            f"{len(long)} of {len(rows)} rows are over {limit} tokens and would lose their "
            f"answer: {', '.join(sorted(set(long)))}. Raise the limit, shorten the prompts, "
            "or pass --drop-too-long to train without them and record it."
        )
    return fits, long


def check_inputs(
    rows: Sequence[dict[str, Any]],
    features: Sequence[tuple[Sequence[int], Sequence[int]]],
    decode: Callable[[list[int]], str],
    end: str,
) -> list[str]:
    """`features` are (input ids, labels) as collated for the model, one per row in order.
    Returns each row's decoded text, with the part the loss sees marked."""
    if len(features) != len(rows):
        raise PreflightError(f"{len(rows)} rows went in and {len(features)} reach the model")
    shown = []
    for row, (ids, labels) in zip(rows, features, strict=True):
        seen = decode([t for t in labels if t != MASKED])
        if seen.removesuffix("\n").removesuffix(end) != answer(row) or end not in seen:
            raise PreflightError(f"{row['id']}: the loss sees {seen!r}, not {answer(row)!r}")
        text = decode([t for t, y in zip(ids, labels, strict=True) if y == MASKED])
        if (user := row["messages"][-2]["content"].strip()) not in text:
            raise PreflightError(f"{row['id']}: the prompt is not whole ({len(user)} characters)")
        shown.append(f"=== {row['id']}\n{text}\n>>> LOSS SEES >>>{seen}<<<\n")
    return shown


def pick_two(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """The shortest row of each class: two answers the model can only tell apart by reading."""
    shortest: dict[str, dict[str, Any]] = {}
    for row in sorted(rows, key=lambda r: len(json.dumps(r["messages"]))):
        shortest.setdefault(json.loads(answer(row))["class"], row)
    if len(shortest) < 2:
        raise PreflightError("the rows hold one class, so nothing tells reading from guessing")
    return list(shortest.values())


def verdicts(
    *, first: float, base: float, by_hand: float, overfit: float, blank: float
) -> dict[str, bool]:
    return {
        "loss at init equals the base model's": abs(first - base) <= SAME_LOSS,
        "loss equals -log p of the answer": abs(first - by_hand) <= SAME_LOSS,
        "one batch is memorized": overfit <= OVERFIT_LOSS,
        # Two different answers behind one blank input: at best a coin toss between them.
        "blank inputs score worse": blank >= 10 * max(overfit, OVERFIT_LOSS),
    }


def _features(trainer: Any) -> list[tuple[list[int], list[int]]]:
    """Every training row through the trainer's own collator, padding removed."""
    out = []
    for item in trainer.train_dataset:
        batch = trainer.data_collator([item])
        keep = batch["attention_mask"][0].bool()
        out.append((batch["input_ids"][0][keep].tolist(), batch["labels"][0][keep].tolist()))
    return out


def inputs(trainer: Any, rows: Sequence[dict[str, Any]], out: Path) -> None:
    """Write what the model gets to `out`, for a person to read, or raise."""
    tok = trainer.processing_class
    shown = check_inputs(rows, _features(trainer), tok.decode, tok.eos_token)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(shown))
    print(f"preflight: {len(shown)} inputs whole; read them in {out}")


def blanked(row: dict[str, Any]) -> dict[str, Any]:
    *head, user, reply = row["messages"]
    return row | {"messages": [*head, user | {"content": BLANK}, reply]}


def learning(make: Callable[[list[dict[str, Any]]], Any], rows: Sequence[dict[str, Any]]) -> None:
    """The three checks that need a model. `make` builds the real trainer on given rows."""
    import torch

    two = pick_two(rows)
    trainer = make([*two, *map(blanked, two)])
    model, collate = trainer.model, trainer.data_collator
    items = list(trainer.train_dataset)
    real, blank = (
        {k: v.to(model.device) for k, v in collate(part).items()} for part in (items[:2], items[2:])
    )

    def loss(batch: dict[str, Any]) -> float:
        model.eval()
        with torch.no_grad():
            return model(**batch).loss.item()

    first = loss(real)
    with model.disable_adapter():
        base = loss(real)
    model.eval()
    target = real["labels"][:, 1:]
    seen_by_loss = target != MASKED
    with torch.no_grad():
        # Answer positions only: every position times the vocabulary is gigabytes.
        logits = model(**real).logits[:, :-1][seen_by_loss].float()
    by_hand = -logits.log_softmax(-1).gather(-1, target[seen_by_loss][:, None]).mean().item()

    if trainer.args.gradient_checkpointing:
        # The trainer turns this on inside train(); without it this loop needs more memory
        # than the training it checks.
        model.gradient_checkpointing_enable()
        model.enable_input_require_grads()
    params = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(params, lr=1e-3)
    overfit, steps = first, 0
    while overfit > OVERFIT_LOSS and steps < OVERFIT_STEPS:
        model.train()
        opt.zero_grad()
        model(**real).loss.backward()
        opt.step()
        steps += 1
        if steps % 5 == 0:
            overfit = loss(real)
    seen = dict(first=first, base=base, by_hand=by_hand, overfit=overfit, blank=loss(blank))
    print("preflight:", ", ".join(f"{k} {v:.4f}" for k, v in seen.items()), f"in {steps} steps")
    results = verdicts(**seen)
    for name, ok in results.items():
        print(f"  {'pass' if ok else 'FAIL'}  {name}")
    if failed := [name for name, ok in results.items() if not ok]:
        raise PreflightError("; ".join(failed))
