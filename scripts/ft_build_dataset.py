"""Build chat-format JSONL for fine-tuning a small model on the CI triage question.

    uv run python scripts/ft_build_dataset.py scenarios-ft/ --out finetune/data

Writes `train.jsonl` from freshly mined case directories (scripts/mine_ci.py output, each
with `raw/run.json`) and `val.jsonl` from `benchmarks/ci/dev`. It never reads
`benchmarks/ci/test`: that split is held out for the one pre-registered comparison
(finetune/PREREGISTRATION.md).

It fails, and writes nothing, when a mined case:
- comes from a repository that has any case in the benchmark (dev or test), or
- has a run id that is already a benchmark case, or
- has no repository recorded.
Mined cases with no truth or a change truth that cites no commit under test are dropped
and counted. Duplicates (the same run id, or the same rendered prompt and answer) keep the
first copy.

Each line is {"messages": [system, user, assistant], "id": ..., "repo": ...}. The user turn
is `application/ci_prompt.render`, the exact text the serving engine sends.
"""

import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from rootcause.adapters.fixtures import discover, load_case
from rootcause.application.ci_prompt import SYSTEM, render, target

ROOT = Path(__file__).resolve().parent.parent
LABELS = ROOT / "benchmarks" / "ci" / "labels.csv"
DEV = ROOT / "benchmarks" / "ci" / "dev"


class LeakageError(RuntimeError):
    pass


def benchmark_index(labels: Path = LABELS) -> tuple[set[str], set[str]]:
    """(repositories, case ids) of every benchmark case, both splits, lowercased repos."""
    with labels.open() as f:
        rows = list(csv.DictReader(f))
    return {r["repo"].lower() for r in rows}, {r["id"] for r in rows}


def run_id(case_id: str) -> str:
    return case_id.rsplit("-", 1)[-1]


def repo_of(case_dir: Path) -> str | None:
    run = case_dir / "raw" / "run.json"
    if not run.exists():
        return None
    repo = json.loads(run.read_text()).get("repository")
    return repo.lower() if isinstance(repo, str) and repo else None


def check_leakage(case_dirs: Iterable[Path], labels: Path = LABELS) -> None:
    repos, ids = benchmark_index(labels)
    bench_runs = {run_id(i) for i in ids}
    problems = []
    for d in case_dirs:
        repo = repo_of(d)
        if repo is None:
            problems.append(f"{d.name}: no repository in raw/run.json")
        elif repo in repos:
            problems.append(f"{d.name}: repository {repo} is in the benchmark")
        if d.name in ids or run_id(d.name) in bench_runs:
            problems.append(f"{d.name}: run is a benchmark case")
    orgs = {r.split("/")[0] for r in repos}
    shared = sorted({r for d in case_dirs if (r := repo_of(d)) and r.split("/")[0] in orgs})
    if shared:
        # Same owner, different repository: not a leak of any case, but CI setups are often
        # shared across an organisation. Reported, not refused.
        print(f"warning: training repositories share an owner with the benchmark: {shared}")
    if problems:
        raise LeakageError(
            f"{len(problems)} training case(s) overlap the benchmark:\n  " + "\n  ".join(problems)
        )


def example(case_dir: Path, repo: str | None) -> dict[str, Any]:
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


def build(case_dirs: list[Path], *, with_repo: bool) -> tuple[list[dict[str, Any]], Counter]:
    out, seen_runs, seen_text = [], set(), set()
    counts: Counter = Counter()
    for d in case_dirs:
        if run_id(d.name) in seen_runs:
            counts["duplicate run"] += 1
            continue
        try:
            ex = example(d, repo_of(d) if with_repo else None)
        except ValueError as exc:
            counts[f"dropped: {str(exc).split(': ', 1)[-1]}"] += 1
            continue
        key = hashlib.sha256(json.dumps(ex["messages"]).encode()).hexdigest()
        if key in seen_text:
            counts["duplicate prompt"] += 1
            continue
        seen_runs.add(run_id(d.name))
        seen_text.add(key)
        out.append(ex)
        counts["kept"] += 1
    return out, counts


def write(rows: list[dict[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("mined", nargs="+", type=Path, help="Directories of mined case directories.")
    ap.add_argument("--out", type=Path, default=ROOT / "finetune" / "data")
    args = ap.parse_args(argv)

    test_dir = (ROOT / "benchmarks" / "ci" / "test").resolve()
    dirs: list[Path] = []
    for root in args.mined:
        if root.resolve() == test_dir or test_dir in root.resolve().parents:
            raise LeakageError(f"{root} is the held-out test split")
        dirs += discover(root)
    if not dirs:
        print("no mined cases found", file=sys.stderr)
        return 1
    check_leakage(dirs)
    train, train_counts = build(dirs, with_repo=True)
    val, val_counts = build(discover(DEV), with_repo=False)
    write(train, args.out / "train.jsonl")
    write(val, args.out / "val.jsonl")
    classes = Counter(json.loads(str(r["messages"][-1]["content"]))["class"] for r in train)
    print(
        f"train: {dict(train_counts)} classes {dict(classes)} "
        f"repos {len({r['repo'] for r in train})}"
    )
    print(f"val (benchmarks/ci/dev): {dict(val_counts)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
