"""Leave-repository-out cross-validation folds over the 168 reviewed benchmark cases.

    uv run python finetune/cv.py --out finetune/cv

The study as run (finetune/PREREGISTRATION.md, deviation D1). Every repository goes to
exactly one of five folds. For fold k, the adapter trains on the other four folds and is
graded on fold k, so each case is predicted by a model that never saw its repository.

Writes, for each fold k:
- `fold{k}/train.jsonl`: chat rows for the four other folds (the training data);
- `fold{k}/cases/`: symlinks to the fold's own case directories (what is graded);
and `folds.json` (repository -> fold, with the class counts per fold) and `all/` (symlinks
to every case, for the base model).

The assignment is deterministic: repositories sorted by case count, largest first, then by
name, each to the fold with the fewest cases so far.
"""

import argparse
import csv
import json
from collections import Counter
from pathlib import Path

from rootcause.adapters.fixtures import discover, load_case
from rootcause.application.ci_prompt import SYSTEM, render, target

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "benchmarks" / "ci"
K = 5


def assign(repo_sizes: dict[str, int], k: int = K) -> dict[str, int]:
    folds = [0] * k
    out: dict[str, int] = {}
    for repo, n in sorted(repo_sizes.items(), key=lambda kv: (-kv[1], kv[0])):
        f = min(range(k), key=lambda i: (folds[i], i))
        out[repo] = f
        folds[f] += n
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, default=ROOT / "finetune" / "cv")
    args = ap.parse_args()

    with (BENCH / "labels.csv").open() as f:
        repo_of = {r["id"]: r["repo"].lower() for r in csv.DictReader(f)}
    paths = discover(BENCH / "dev") + discover(BENCH / "test")
    by_id = {p.name: p for p in paths}
    assert set(by_id) == set(repo_of), "labels.csv and the case directories disagree"

    fold_of_repo = assign(Counter(repo_of.values()))
    rows: dict[str, dict] = {}
    classes: dict[int, Counter] = {i: Counter() for i in range(K)}
    for cid, path in sorted(by_id.items()):
        case = load_case(path)
        answer = target(case)
        rows[cid] = {
            "id": cid,
            "repo": repo_of[cid],
            "messages": [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": render(case)},
                {"role": "assistant", "content": answer},
            ],
        }
        classes[fold_of_repo[repo_of[cid]]][json.loads(answer)["class"]] += 1

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "all").mkdir(exist_ok=True)
    for cid, path in by_id.items():
        link = args.out / "all" / cid
        if not link.exists():
            link.symlink_to(path.resolve())
    for k in range(K):
        fold = args.out / f"fold{k}"
        (fold / "cases").mkdir(parents=True, exist_ok=True)
        train = [r for cid, r in rows.items() if fold_of_repo[repo_of[cid]] != k]
        held = [cid for cid in rows if fold_of_repo[repo_of[cid]] == k]
        assert not {r["repo"] for r in train} & {repo_of[c] for c in held}, "repository leak"
        (fold / "train.jsonl").write_text("".join(json.dumps(r) + "\n" for r in train))
        for cid in held:
            link = fold / "cases" / cid
            if not link.exists():
                link.symlink_to(by_id[cid].resolve())
    summary = {
        "folds": {
            k: {
                "repos": sorted(r for r, f in fold_of_repo.items() if f == k),
                "cases": sum(classes[k].values()),
                "classes": dict(classes[k]),
            }
            for k in range(K)
        },
    }
    (args.out / "folds.json").write_text(json.dumps(summary, indent=2) + "\n")
    for k, v in summary["folds"].items():
        print(f"fold {k}: {v['cases']} cases, {len(v['repos'])} repos, {v['classes']}")


if __name__ == "__main__":
    main()
