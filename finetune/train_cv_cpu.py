"""Train one cross-validation fold's LoRA adapter on CPU (PREREGISTRATION.md, D1 to D4).

    .venv-cpu/bin/python finetune/train_cv_cpu.py --fold 0

Same LoRA and optimizer settings as train_lora.py, with the changes the deviations record:
the 0.5B base model, float32, batch 1 with 8 accumulation steps, and a fixed 3 epochs with
no checkpoint selection (no validation split remains: every case is in some fold's test).
Loss is on the answer tokens only.
"""

import argparse
import hashlib
import json
import sys
import time
from importlib.metadata import version
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import preflight  # noqa: E402
from common import BASE_REVISION, refuse_test_split, revision_note  # noqa: E402

MAX_LENGTH = 4096


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--fold", type=int, required=True)
    ap.add_argument("--cv", type=Path, default=ROOT / "cv")
    ap.add_argument("--base", default="Qwen/Qwen2.5-0.5B-Instruct")
    ap.add_argument("--epochs", type=float, default=3)
    ap.add_argument("--max-steps", type=int, default=-1, help="For timing only.")
    ap.add_argument("--revision", default=BASE_REVISION, help="Hub commit of --base.")
    ap.add_argument("--seed", type=int, default=20261204)
    ap.add_argument("--drop-too-long", action="store_true", help="Leave out rows over the limit.")
    ap.add_argument("--preflight", action="store_true", help="Check the training, then stop.")
    args = ap.parse_args()
    refuse_test_split(args.cv)

    from datasets import Dataset
    from peft import LoraConfig
    from transformers import AutoTokenizer
    from trl import SFTConfig, SFTTrainer

    data = args.cv / f"fold{args.fold}" / "train.jsonl"
    rows = [json.loads(line) for line in data.read_text().splitlines() if line.strip()]
    out = args.cv / f"fold{args.fold}" / "lora"
    config = SFTConfig(
        output_dir=str(out / "ckpt"),
        num_train_epochs=args.epochs,
        max_steps=args.max_steps,
        learning_rate=2e-4,
        lr_scheduler_type="cosine",
        warmup_steps=0.05,  # a float is a ratio of total steps (transformers 5)
        per_device_train_batch_size=1,
        gradient_accumulation_steps=8,
        max_length=MAX_LENGTH,
        completion_only_loss=True,
        bf16=False,
        use_cpu=True,
        save_strategy="no",
        logging_steps=5,
        report_to="none",
        model_init_kwargs={"revision": args.revision} if args.revision else None,
        seed=args.seed,
    )
    peft_config = LoraConfig(
        r=16, lora_alpha=32, lora_dropout=0.05, target_modules="all-linear", task_type="CAUSAL_LM"
    )
    tok = AutoTokenizer.from_pretrained(args.base, revision=args.revision)
    rows, dropped = preflight.fit_rows(rows, tok, MAX_LENGTH, drop=args.drop_too_long)

    def make(rows: list[dict]) -> SFTTrainer:
        train = Dataset.from_list(
            [{"prompt": r["messages"][:-1], "completion": r["messages"][-1:]} for r in rows]
        )
        return SFTTrainer(
            model=args.base, args=config, train_dataset=train, peft_config=peft_config
        )

    if args.preflight:
        preflight.learning(make, rows)
    trainer = make(rows)
    preflight.inputs(trainer, rows, out / "inputs.txt")
    if args.preflight:
        return
    started = time.time()
    trainer.train()
    if args.max_steps > 0:
        print(f"{args.max_steps} steps in {time.time() - started:.0f}s")
        return
    adapter = out / "adapter"
    trainer.save_model(str(adapter))
    run = {
        "fold": args.fold,
        "base": args.base,
        "base_revision": revision_note(args.revision),
        "train_rows": len(rows),
        "dropped_too_long": dropped,
        "train_sha256": hashlib.sha256(data.read_bytes()).hexdigest(),
        "train_seconds": round(time.time() - started),
        "final_train_loss": trainer.state.log_history[-1].get("train_loss"),
        "log": trainer.state.log_history,
        "versions": {p: version(p) for p in ("torch", "transformers", "trl", "peft")},
    }
    (out / "run.json").write_text(json.dumps(run, indent=2) + "\n")
    print(json.dumps({k: v for k, v in run.items() if k != "log"}, indent=2))


if __name__ == "__main__":
    main()
