#!/usr/bin/env bash
# Serve base and the five adapters on CPU, grade every fold with rootcause's own sweep and
# grader, then write the pre-registered readings (PREREGISTRATION.md, D4).
set -euo pipefail
cd "$(dirname "$0")/.."
PORT="${PORT:-8000}"
for k in 0 1 2 3 4; do test -d "finetune/cv/fold$k/lora/adapter" || { echo "fold $k not trained" >&2; exit 1; }; done
.venv-cpu/bin/python finetune/serve_cpu.py --port "$PORT" > finetune/cv/serve.log 2>&1 &
SERVER=$!
trap 'kill $SERVER' EXIT
for _ in $(seq 1 120); do curl -sf "http://localhost:$PORT/v1/models" > /dev/null && break; sleep 2; done
curl -sf "http://localhost:$PORT/v1/models"; echo
export ROOTCAUSE_OPENAI_BASE_URL="http://localhost:$PORT/v1"
for k in 0 1 2 3 4; do
  uv run rootcause sweep "finetune/cv/sweep-fold$k.yaml" --concurrency 1
done
uv run python finetune/analyze_cv.py
