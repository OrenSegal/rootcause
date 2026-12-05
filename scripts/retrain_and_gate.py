"""Retrain the triage adapter on the latest benchmark version and ship it only through the
pre-registered gate (docs/flywheel.md, finetune/PREREGISTRATION.md "Decision rules").

    uv run python scripts/retrain_and_gate.py \\
        --serve-cmd 'vllm serve Qwen/Qwen2.5-1.5B-Instruct --enable-lora \\
            --lora-modules current={current} candidate={candidate} --max-lora-rank 16'

Steps, each written under --work (default finetune/out/flywheel/v{N}/):

1. Link the version's train and held-out splits (scripts/freeze_ci_benchmark.py
   materialize). Each case's hash must match the manifest.
2. Build train.jsonl from the train split and val.jsonl from a fixed fifth of the train
   repositories (for checkpoint selection only). The held-out split is never read here,
   and the script stops if a repository is in both splits.
3. Train the candidate adapter (--train-cmd; finetune/train_lora.py by default).
4. Serve the current adapter as "current" and the candidate as "candidate" on one
   OpenAI-compatible server (--serve-cmd, or a server already at
   ROOTCAUSE_OPENAI_BASE_URL), and sweep both on the held-out split.
5. `rootcause diff` current against candidate: all cases, then each class.
6. Mutation-test the grader on the held-out split (application/grader_check.py).
7. Decide with application/flywheel.decide. Only on "promote" is finetune/CURRENT_ADAPTER.json
   rewritten to name the candidate. The decision and every input hash go to gate.json.

With no finetune/CURRENT_ADAPTER.json, "current" is the base model with no adapter, under
the name the server gives it (vLLM: the --base model id).
--results SWEEP_DIR skips steps 3 and 4 and gates a finished sweep with configs named
current and candidate.
"""

import argparse
import hashlib
import json
import os
import shlex
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml

from rootcause.adapters import benchmark_versions as bv
from rootcause.adapters.fixtures import load_case
from rootcause.application.ci_prompt import SYSTEM, render, target
from rootcause.application.diff import DiffReport
from rootcause.application.flywheel import GateDecision, Manifest, decide, gate_markdown
from rootcause.composition import grader_check_dir

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "benchmarks" / "ci"
CURRENT = ROOT / "finetune" / "CURRENT_ADAPTER.json"
DEFAULT_TRAIN = (
    ".venv-gpu/bin/python finetune/train_lora.py --base {base} --data {data} --out {out}"
)
DEFAULT_BASE = "Qwen/Qwen2.5-1.5B-Instruct"
VAL_SHARE = 0.2
CLASSES = ("change", "not_change")

Runner = Callable[[Sequence[str]], str]


def run(cmd: Sequence[str]) -> str:
    print("+", shlex.join(cmd), flush=True)
    return subprocess.run(cmd, check=True, text=True, capture_output=True, cwd=ROOT).stdout


def in_val(repo: str, share: float = VAL_SHARE) -> bool:
    """A fixed share of train repositories, by hash, holds the validation cases."""
    digest = hashlib.sha256(f"val:{repo.lower()}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64 < share


def example(case_dir: Path, repo: str) -> dict[str, Any]:
    case = load_case(case_dir)
    return {
        "id": case.scenario.id,
        "repo": repo,
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": render(case)},
            {"role": "assistant", "content": target(case)},
        ],
    }


def build_dataset(manifest: Manifest, root: Path, out: Path) -> dict[str, int]:
    """train.jsonl and val.jsonl from the train split only, split by repository."""
    heldout = {c.repo.lower() for c in manifest.split("heldout")}
    train = manifest.split("train")
    if shared := sorted({c.repo for c in train if c.repo.lower() in heldout}):
        raise SystemExit(f"repositories in both splits: {shared}")
    rows: dict[str, list[dict[str, Any]]] = {"train": [], "val": []}
    for c in train:
        rows["val" if in_val(c.repo) else "train"].append(example(root / c.path, c.repo))
    if not rows["val"]:  # a tiny split: keep checkpoint selection possible
        rows["val"].append(rows["train"].pop())
    out.mkdir(parents=True, exist_ok=True)
    for name, part in rows.items():
        (out / f"{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in part))
    return {name: len(part) for name, part in rows.items()}


def sweep_spec(heldout_dir: Path, current_model: str) -> dict[str, Any]:
    return {
        "name": "flywheel-gate",
        "repeats": 1,
        "scenarios": str(heldout_dir),
        "configs": [
            {"name": "current", "provider": "openai-compat", "model": current_model},
            {"name": "candidate", "provider": "openai-compat", "model": "candidate"},
        ],
    }


def diffs(results: Path, runner: Runner = run) -> tuple[DiffReport, dict[str, DiffReport]]:
    """`rootcause diff` current against candidate, on all cases and on each class."""
    cli = [sys.executable, "-c", "from rootcause.interfaces.cli import app; app()", "diff"]
    a, b = f"{results}:current", f"{results}:candidate"

    def one(*extra: str) -> DiffReport:
        return DiffReport.model_validate_json(runner([*cli, a, b, "--json", *extra]))

    by_class = {}
    for cls in CLASSES:
        try:
            by_class[cls] = one("--class", cls)
        except subprocess.CalledProcessError as e:  # fewer than 2 cases of this class
            print(f"no diff for class {cls}: {e.stderr or e}", file=sys.stderr)
    return one(), by_class


def adapter_hash(path: Path) -> str:
    return bv.case_hash(path) if path.is_dir() else ""


def wait_for(url: str, seconds: int = 600) -> None:
    for _ in range(seconds // 5):
        try:
            urllib.request.urlopen(f"{url}/models", timeout=5)
            return
        except OSError:
            time.sleep(5)
    raise SystemExit(f"no server at {url} after {seconds} s")


def gate(
    manifest: Manifest,
    results: Path,
    heldout_dir: Path,
    *,
    runner: Runner = run,
) -> tuple[GateDecision, dict[str, Any]]:
    overall, by_class = diffs(results, runner)
    grader = grader_check_dir(heldout_dir)
    decision = decide(overall, by_class, grader_can_fail=grader.can_fail)
    record = {
        "version": manifest.version,
        "manifest_sha256": hashlib.sha256(manifest.model_dump_json().encode()).hexdigest(),
        "heldout_cases": len(manifest.split("heldout")),
        "results": str(results),
        "decision": decision.model_dump(),
        "diff_all": overall.model_dump(),
        "diff_by_class": {k: v.model_dump() for k, v in by_class.items()},
        "grader": grader.model_dump(),
        "grader_markdown": grader.markdown(),
    }
    return decision, record


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--version", type=int, default=None, help="Default: the latest version.")
    ap.add_argument("--work", type=Path, default=None)
    ap.add_argument("--base", default=DEFAULT_BASE)
    ap.add_argument("--train-cmd", default=DEFAULT_TRAIN, help="{base} {data} {out} are filled in.")
    ap.add_argument("--serve-cmd", default=None, help="{current} {candidate} are adapter paths.")
    ap.add_argument("--results", type=Path, default=None, help="Gate a finished sweep only.")
    ap.add_argument("--no-promote", action="store_true", help="Decide, but change nothing.")
    args = ap.parse_args(argv)

    manifest = bv.read_manifest(BENCH, args.version)
    if manifest is None:
        print("no frozen version: run scripts/freeze_ci_benchmark.py version", file=sys.stderr)
        return 1
    work = args.work or ROOT / "finetune" / "out" / "flywheel" / f"v{manifest.version}"
    train_dir, heldout_dir = work / "train", work / "heldout"
    bv.materialize(manifest, "train", ROOT, train_dir)
    bv.materialize(manifest, "heldout", ROOT, heldout_dir)
    current = json.loads(CURRENT.read_text()) if CURRENT.exists() else None
    candidate = work / "adapter"

    results = args.results
    if results is None:
        counts = build_dataset(manifest, ROOT, work / "data")
        print(f"dataset: {counts}")
        fill = {"base": args.base, "data": work / "data", "out": candidate}
        subprocess.run(shlex.split(args.train_cmd.format(**fill)), check=True, cwd=ROOT)
        server = None
        if args.serve_cmd:
            cur = current["adapter"] if current else candidate  # unused name when no adapter
            cmd = args.serve_cmd.format(current=cur, candidate=candidate / "adapter")
            server = subprocess.Popen(shlex.split(cmd), cwd=ROOT)
        url = os.environ.setdefault("ROOTCAUSE_OPENAI_BASE_URL", "http://localhost:8000/v1")
        try:
            wait_for(url)
            spec = work / "sweep.yaml"
            spec.write_text(
                yaml.safe_dump(sweep_spec(heldout_dir, "current" if current else args.base))
            )
            results = work / "results"
            run([sys.executable, "-c", "from rootcause.interfaces.cli import app; app()",
                 "sweep", str(spec), "--out", str(results)])  # fmt: skip
        finally:
            if server is not None:
                server.terminate()

    decision, record = gate(manifest, results, heldout_dir)
    record |= {
        "decided_at": datetime.now(UTC).isoformat(),
        "current": current,
        "candidate": str(candidate),
        "candidate_sha256": adapter_hash(candidate),
        "heldout_ids": [c.id for c in manifest.split("heldout")],
    }
    work.mkdir(parents=True, exist_ok=True)
    (work / "gate.json").write_text(json.dumps(record, indent=2, default=str) + "\n")
    (work / "gate.md").write_text(gate_markdown(decision) + "\n" + record["grader_markdown"])
    print(gate_markdown(decision))
    print(record["grader_markdown"])
    if decision.verdict == "promote" and not args.no_promote:
        CURRENT.write_text(
            json.dumps(
                {
                    "adapter": str(candidate / "adapter"),
                    "sha256": record["candidate_sha256"],
                    "version": manifest.version,
                    "gate": str(work / "gate.json"),
                },
                indent=2,
            )
            + "\n"
        )
        print(f"promoted: {CURRENT} names the candidate")
    return 0


if __name__ == "__main__":
    sys.exit(main())
