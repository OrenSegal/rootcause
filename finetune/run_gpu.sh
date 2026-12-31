#!/usr/bin/env bash
# Train the LoRA adapter, serve base and tuned with vLLM, and run the pre-registered sweep.
# Run on one Linux GPU box (24 GB or more, for example an L4, A10G or L40S) from the repo
# root, after scripts/ft_build_dataset.py has written finetune/data/.
#
#   bash finetune/run_gpu.sh
#
# Writes finetune/out/triage-lora/ and results/sweeps/ci-dev-finetune/ and
# results/sweeps/ci-test-finetune/.
set -euo pipefail

BASE="${BASE:-Qwen/Qwen2.5-1.5B-Instruct}"
PORT="${PORT:-8000}"
test -s finetune/data/train.jsonl || { echo "run scripts/ft_build_dataset.py first" >&2; exit 1; }

# 1. A separate Python 3.12 environment for the GPU stack.
uv venv --python 3.12 .venv-gpu
uv pip install --python .venv-gpu -r finetune/requirements.txt

# 2. Train.
.venv-gpu/bin/python finetune/train_lora.py --base "$BASE" --data finetune/data \
  --out finetune/out/triage-lora --drop-too-long

# 3. Serve the base as "base" and base plus adapter as "triage".
.venv-gpu/bin/vllm serve "$BASE" --port "$PORT" --served-model-name base \
  --enable-lora --lora-modules triage=finetune/out/triage-lora/adapter \
  --max-model-len 8192 --max-lora-rank 16 > finetune/out/vllm.log 2>&1 &
VLLM=$!
trap 'kill $VLLM' EXIT
for _ in $(seq 1 120); do
  curl -sf "http://localhost:$PORT/v1/models" > /dev/null && break
  sleep 5
done
curl -sf "http://localhost:$PORT/v1/models" > /dev/null || { tail finetune/out/vllm.log; exit 1; }

# 4. Sanity on dev, then the held-out run. The rootcause project environment is Python 3.14.
export ROOTCAUSE_OPENAI_BASE_URL="http://localhost:$PORT/v1"
uv sync --locked
uv run rootcause sweep sweeps/ci-dev-finetune.yaml --concurrency 8
uv run rootcause sweep sweeps/ci-test-finetune.yaml --concurrency 8

# 5. The pre-registered readings.
T=results/sweeps/ci-test-finetune
uv run rootcause report "$T"
uv run rootcause diff "$T:qwen-base" "$T:qwen-triage-lora"
uv run rootcause diff "$T:qwen-base" "$T:qwen-triage-lora" --class change
uv run rootcause diff "$T:qwen-base" "$T:qwen-triage-lora" --class not_change
uv run rootcause diff "$T:qwen-base" "$T:qwen-triage-lora" --cases finetune/single-commit-test.txt
uv run rootcause diff "$T:heuristic" "$T:qwen-triage-lora"
uv run rootcause diff "$T:heuristic" "$T:qwen-triage-lora" --cases finetune/single-commit-test.txt
