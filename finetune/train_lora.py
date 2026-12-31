"""LoRA fine-tune of a small instruct model on the CI triage question.

    python finetune/train_lora.py --data finetune/data --out finetune/out/triage-lora

Reads `train.jsonl` and `val.jsonl` from scripts/ft_build_dataset.py. Trains with TRL's
SFTTrainer on the prompt-completion form, so the loss covers only the assistant's JSON
answer, not the prompt. Validation is benchmarks/ci/dev, used to pick the checkpoint by
validation loss. The held-out test split is never read here.

Writes the adapter, the tokenizer and `run.json` (settings, data hashes, library versions)
so a result can be traced to the exact data and settings that made it.

Runs in its own Python 3.12 environment (finetune/requirements.txt), not in the rootcause
project environment.
"""

import argparse
import hashlib
import json
import random
import sys
from importlib.metadata import version
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import preflight
from common import BASE_REVISION, refuse_test_split, revision_note


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def to_prompt_completion(rows: list[dict]) -> list[dict]:
    return [{"prompt": r["messages"][:-1], "completion": r["messages"][-1:]} for r in rows]


def balance(rows: list[dict], seed: int) -> list[dict]:
    """Oversample the smaller class to the size of the larger one."""
    by_class: dict[str, list[dict]] = {}
    for r in rows:
        by_class.setdefault(json.loads(r["messages"][-1]["content"])["class"], []).append(r)
    top = max(len(v) for v in by_class.values())
    rng = random.Random(seed)
    out = [r for v in by_class.values() for r in v + rng.choices(v, k=top - len(v))]
    rng.shuffle(out)
    return out


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data", type=Path, default=Path("finetune/data"))
    ap.add_argument("--out", type=Path, default=Path("finetune/out/triage-lora"))
    ap.add_argument("--base", default="Qwen/Qwen2.5-1.5B-Instruct")
    ap.add_argument("--epochs", type=float, default=3)
    ap.add_argument("--lr", type=float, default=2e-4)
    ap.add_argument("--rank", type=int, default=16)
    ap.add_argument("--max-length", type=int, default=4096)
    ap.add_argument("--batch", type=int, default=2)
    ap.add_argument("--grad-accum", type=int, default=8)
    ap.add_argument("--balance", action="store_true", help="Oversample the smaller class.")
    ap.add_argument("--revision", default=BASE_REVISION, help="Hub commit of --base.")
    ap.add_argument("--seed", type=int, default=20261204)
    ap.add_argument("--drop-too-long", action="store_true", help="Leave out rows over the limit.")
    ap.add_argument("--preflight", action="store_true", help="Check the training, then stop.")
    args = ap.parse_args()
    refuse_test_split(args.data)

    # Heavy imports after argument parsing, so --help works without a GPU stack.
    from datasets import Dataset
    from peft import LoraConfig
    from transformers import AutoTokenizer
    from trl import SFTConfig, SFTTrainer

    train_rows, val_rows = load(args.data / "train.jsonl"), load(args.data / "val.jsonl")
    if args.balance:
        train_rows = balance(train_rows, args.seed)
    tok = AutoTokenizer.from_pretrained(args.base, revision=args.revision)
    fit = {"limit": args.max_length, "drop": args.drop_too_long}
    train_rows, dropped = preflight.fit_rows(train_rows, tok, **fit)
    val_rows, val_dropped = preflight.fit_rows(val_rows, tok, **fit)
    val = Dataset.from_list(to_prompt_completion(val_rows))

    config = SFTConfig(
        output_dir=str(args.out),
        num_train_epochs=args.epochs,
        learning_rate=args.lr,
        lr_scheduler_type="cosine",
        warmup_steps=0.05,  # a float is a ratio of total steps (transformers 5)
        per_device_train_batch_size=args.batch,
        per_device_eval_batch_size=args.batch,
        gradient_accumulation_steps=args.grad_accum,
        gradient_checkpointing=True,
        max_length=args.max_length,
        completion_only_loss=True,
        bf16=True,
        eval_strategy="epoch",
        save_strategy="epoch",
        load_best_model_at_end=True,
        metric_for_best_model="eval_loss",
        save_total_limit=2,
        logging_steps=10,
        report_to="none",
        model_init_kwargs={"revision": args.revision} if args.revision else None,
        seed=args.seed,
    )
    peft_config = LoraConfig(
        r=args.rank,
        lora_alpha=2 * args.rank,
        lora_dropout=0.05,
        target_modules="all-linear",
        task_type="CAUSAL_LM",
    )

    def make(rows: list[dict]) -> SFTTrainer:
        return SFTTrainer(
            model=args.base,
            args=config,
            train_dataset=Dataset.from_list(to_prompt_completion(rows)),
            eval_dataset=val,
            peft_config=peft_config,
        )

    if args.preflight:
        preflight.learning(make, train_rows)
    trainer = make(train_rows)
    preflight.inputs(trainer, train_rows, args.out / "inputs.txt")
    if args.preflight:
        return
    trainer.train()
    adapter = args.out / "adapter"
    trainer.save_model(str(adapter))
    trainer.processing_class.save_pretrained(str(adapter))
    run = {
        "base": args.base,
        "base_revision": revision_note(args.revision),
        "settings": {k: str(v) for k, v in vars(args).items()},
        "train_rows": len(train_rows),
        "val_rows": len(val_rows),
        "dropped_too_long": dropped,
        "val_dropped_too_long": val_dropped,
        "train_sha256": sha256(args.data / "train.jsonl"),
        "val_sha256": sha256(args.data / "val.jsonl"),
        "best_eval_loss": trainer.state.best_metric,
        "versions": {p: version(p) for p in ("torch", "transformers", "trl", "peft")},
    }
    (args.out / "run.json").write_text(json.dumps(run, indent=2) + "\n")
    print(json.dumps(run, indent=2))


if __name__ == "__main__":
    main()
