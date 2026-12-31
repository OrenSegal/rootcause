# Fine-tuning a small model for CI triage

This directory trains a LoRA adapter for `Qwen/Qwen2.5-1.5B-Instruct`. The adapter answers one question about a failed CI run: did a commit under test cause the failure, and which commit? The rootcause harness then grades the base model and the tuned model on the held-out CI benchmark, with the same grader as all other results.

**Status: results in [RESULTS.md](RESULTS.md).** The study ran as leave-repository-out cross-validation of `Qwen2.5-0.5B-Instruct` on CPU (deviations D1 to D6 in [PREREGISTRATION.md](PREREGISTRATION.md)), not as the GPU plan below. Fine-tuning raised balanced accuracy from 39% to 55%. The tuned model does not beat blaming the head commit on single-commit cases. The procedure below is the original GPU plan, for a run with mined training data.

Environment: `finetune/requirements.txt` is compiled for Python 3.12 (`uv pip compile --python-version 3.12`), while the project is >= 3.14 (`pyproject.toml`). The training stack (torch, trl, peft) is a separate environment from `uv sync`; use Python 3.12 for it. It could not be recompiled for 3.14 offline. The base model is not revision-pinned yet: set `BASE_REVISION` in `finetune/common.py` (see the note there). The GPU path (`train_lora.py`, `run_gpu.sh`) is the unrun original plan; the results rest on the CPU path.

## Pipeline

```mermaid
flowchart LR
  GH["Public GitHub repositories<br/>not in benchmarks/ci"] -->|scripts/mine_ci.py| MINED["scenarios-ft/<br/>mined cases, rule labels"]
  MINED -->|scripts/ft_build_dataset.py<br/>leakage check, dedupe| TRAIN["finetune/data/train.jsonl"]
  DEV["benchmarks/ci/dev"] -->|scripts/ft_build_dataset.py| VAL["finetune/data/val.jsonl"]
  TRAIN --> LORA["finetune/train_lora.py<br/>TRL SFT + LoRA"]
  VAL -->|checkpoint selection| LORA
  LORA --> ADAPTER["LoRA adapter"]
  ADAPTER --> VLLM["vLLM server<br/>base and triage"]
  TEST["benchmarks/ci/test<br/>held out"] --> SWEEP["rootcause sweep<br/>provider openai-compat"]
  VLLM --> SWEEP
  SWEEP --> DIFF["rootcause diff<br/>paired by case"]
```

## Parts

| file | what it does |
|---|---|
| `src/rootcause/application/ci_prompt.py` | Makes the prompt from a case, the target answer from the truth, and a `Diagnosis` from the reply. Training and evaluation use the same code. |
| `src/rootcause/adapters/openai_compat.py` | The `openai-compat` provider. It sends one request per case to an OpenAI-compatible server. Cost is $0. It records the wall time. |
| `scripts/ft_build_dataset.py` | Makes `train.jsonl` from mined cases and `val.jsonl` from `benchmarks/ci/dev`. It stops if a training case comes from a benchmark repository or is a benchmark run. It never reads the test split. |
| `finetune/train_lora.py` | Trains the adapter. The loss is on the answer tokens only. |
| `finetune/preflight.py` | Checks that the training itself works, before it starts. |
| `finetune/run_gpu.sh` | Trains, starts vLLM, runs the dev and test sweeps, and prints the pre-registered comparisons. |
| `finetune/requirements.txt` | Pinned GPU environment (Python 3.12), from `requirements.in`. |
| `sweeps/ci-test-finetune.yaml` | The pre-registered held-out sweep. |
| `tests/test_finetune.py` | Tests for the format, the provider and the dataset builder. |

## Procedure

### 1. Mine training cases (any computer with `gh`)

Use repositories that have no case in `benchmarks/ci`. Use repositories whose owner also has no benchmark case, if possible. This list obeys both rules:

```bash
SINCE=$(date -d '85 days ago' +%F)   # GitHub deletes logs after 90 days
uv run python scripts/mine_ci.py \
  psf/requests psf/black Textualize/rich Textualize/textual tox-dev/tox \
  sqlalchemy/sqlalchemy celery/celery httpie/cli python-pillow/Pillow \
  statsmodels/statsmodels scipy/scipy pymc-devs/pymc mitmproxy/mitmproxy \
  marshmallow-code/marshmallow pylint-dev/pylint PyCQA/flake8 \
  more-itertools/more-itertools wagtail/wagtail pyinstaller/pyinstaller \
  --since "$SINCE" --out scenarios-ft/breaks --max-per-repo 40
uv run python scripts/mine_ci.py <the same repositories> \
  --since "$SINCE" --out scenarios-ft/rerun --rerun-only --max-kept 15
```

Some of these repositories were mined in earlier benchmark rounds, but none has a case in `benchmarks/ci`. They do not leak a test case. The second command gives `not_change` cases. Without it, the training data has few `not_change` cases.

### 2. Build the dataset

```bash
uv run python scripts/ft_build_dataset.py scenarios-ft/breaks scenarios-ft/rerun
```

The command prints the counts. If it keeps fewer than 150 training cases, stop. Mine more repositories. Do not change other settings.

### 3. Train and evaluate (one Linux GPU box)

Use a box with a GPU of 24 GB or more, for example an NVIDIA L4, A10G or L40S. Copy the repository and `finetune/data/` to the box. Then run this command from the repository root:

```bash
bash finetune/run_gpu.sh
```

The command trains the adapter, serves `base` and `triage` with vLLM, runs `sweeps/ci-dev-finetune.yaml` and `sweeps/ci-test-finetune.yaml`, and prints the comparisons.

To check the training before you pay for it, add `--preflight` to either trainer. It runs four checks from [Karpathy's recipe](https://karpathy.github.io/2019/04/25/recipe/) on the real model and stops: every decoded input is whole, the loss at init is the base model's, two cases can be memorized, and blanked inputs score worse. It took about a minute for the 0.5B model on 4 CPU cores. The input check also runs before every training and writes `inputs.txt`, the exact text the model gets. Read it.

### 4. Record the result

Commit `results/sweeps/ci-test-finetune/` and `finetune/out/triage-lora/run.json`. Write the result with the decision rules in `PREREGISTRATION.md`. Do not commit the adapter weights.

## Time and cost (estimates, not measured)

| step | time on one L4 or A10G |
|---|---|
| install the GPU environment | 5 to 10 minutes |
| training, about 400 cases of up to 4,096 tokens, 3 epochs | 20 to 45 minutes |
| two sweeps, 168 cases for each of two models | under 10 minutes |

On a rented L4 or A10G at about $0.50 to $1.20 for each hour, the full procedure costs about $1 to $3. Mining uses only `gh` and costs nothing, but it can take some hours because of GitHub API rate limits.

## Limits

- The training labels come from automatic rules and have no review. The model can learn the errors of the rules.
- The provider sends one prompt and gets one answer. It does not use the tool loop of the other providers, so compare its results only with other single-shot results or with the baselines.
- With 117 test cases, a gain smaller than about 10 to 17 points can show as "no detectable difference". See the table in `PREREGISTRATION.md`.
