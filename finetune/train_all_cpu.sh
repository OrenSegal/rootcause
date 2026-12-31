#!/usr/bin/env bash
# Train the five cross-validation adapters on CPU, one after the other (PREREGISTRATION.md D1-D3).
# A fold with a finished adapter is skipped, so the script can be started again after a stop.
set -euo pipefail
cd "$(dirname "$0")/.."
export HF_HUB_DISABLE_PROGRESS_BARS=1 TOKENIZERS_PARALLELISM=false
for k in 0 1 2 3 4; do
  if [ -s "finetune/cv/fold$k/lora/run.json" ]; then echo "fold $k done"; continue; fi
  echo "fold $k start $(date -u +%FT%TZ)"
  .venv-cpu/bin/python finetune/train_cv_cpu.py --fold "$k" --epochs 2 --drop-too-long
  echo "fold $k end $(date -u +%FT%TZ)"
done
