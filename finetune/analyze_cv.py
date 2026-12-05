"""The pre-registered readings of the cross-validation study (PREREGISTRATION.md, D4, D5).

    uv run python finetune/analyze_cv.py

Joins the five fold sweeps (results/sweeps/cv-fold{k}) into one answer per case and
configuration, adds the commit-count rule, and writes finetune/cv/results/:
- `<config>.jsonl`: one record per case, the form `rootcause diff` reads;
- `single-commit.txt`, `test-split.txt`: the case lists for the secondary readings;
- `readings.md`: every comparison `rootcause diff` makes, then the no-answer rate, the
  answer classes and the training runs.
No threshold or reading here is chosen after seeing a result: they are the ones in D4.
"""

import csv
import json
import subprocess
from collections import Counter
from pathlib import Path

from rootcause.application.diff import RunRecord
from rootcause.composition import read_results, read_sweep

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "finetune" / "cv" / "results"
FOLDS = [ROOT / "results" / "sweeps" / f"cv-fold{k}" for k in range(5)]
CONFIGS = ("heuristic", "qwen-base", "qwen-cv")


def commit_count_rule(row: dict[str, str]) -> RunRecord:
    """'Not caused' with more than one commit under test, otherwise blame the head commit."""
    single = row["commits_under_test"] == "1"
    if row["class"] == "change":
        passed = single and row["head_commit"][:10] == row["guilty_commit"][:10]
    else:
        passed = not single
    return RunRecord(case=row["id"], passed=passed, truth_class=row["class"])  # type: ignore[arg-type]


def diff(a: str, b: str, *extra: str) -> str:
    out = subprocess.run(
        ["uv", "run", "rootcause", "diff", str(OUT / f"{a}.jsonl"), str(OUT / f"{b}.jsonl"),
         *extra],
        capture_output=True, text=True, cwd=ROOT,
    )  # fmt: skip
    return out.stdout or out.stderr


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with (ROOT / "benchmarks" / "ci" / "labels.csv").open() as f:
        labels = list(csv.DictReader(f))
    (OUT / "single-commit.txt").write_text(
        "".join(r["id"] + "\n" for r in labels if r["commits_under_test"] == "1")
    )
    (OUT / "test-split.txt").write_text(
        "".join(r["id"] + "\n" for r in labels if r["split"] == "test")
    )
    for config in CONFIGS:
        records = [rec for fold in FOLDS for rec in read_results(f"{fold}:{config}")]
        cases = Counter(r.case for r in records)
        assert len(cases) == len(labels) and max(cases.values()) == 1, (config, len(cases))
        (OUT / f"{config}.jsonl").write_text(
            "".join(r.model_dump_json(exclude_none=True) + "\n" for r in records)
        )
    (OUT / "commit-count.jsonl").write_text(
        "".join(commit_count_rule(r).model_dump_json() + "\n" for r in labels)
    )

    single, test = str(OUT / "single-commit.txt"), str(OUT / "test-split.txt")
    readings = [
        ("Primary: qwen-base vs qwen-cv, all 168", "qwen-base", "qwen-cv", ()),
        ("change cases", "qwen-base", "qwen-cv", ("--class", "change")),
        ("not_change cases", "qwen-base", "qwen-cv", ("--class", "not_change")),
        ("single-commit cases", "qwen-base", "qwen-cv", ("--cases", single)),
        ("test-split cases", "qwen-base", "qwen-cv", ("--cases", test)),
        ("heuristic vs qwen-cv, all", "heuristic", "qwen-cv", ()),
        ("heuristic vs qwen-cv, single-commit", "heuristic", "qwen-cv", ("--cases", single)),
        ("commit-count rule vs qwen-cv, all", "commit-count", "qwen-cv", ()),
        ("commit-count rule vs qwen-cv, single-commit", "commit-count", "qwen-cv",
         ("--cases", single)),
    ]  # fmt: skip
    md = ["# Cross-validation readings", ""]
    for title, a, b, extra in readings:
        md += [f"## {title}", "", diff(a, b, *extra).strip(), ""]

    md += ["## Answers", "", "| config | answered | no answer | said change | said not_change |",
           "|---|---|---|---|---|"]  # fmt: skip
    for config in ("qwen-base", "qwen-cv"):
        said: Counter[str] = Counter()
        for fold in FOLDS:
            rows, _ = read_sweep(fold)
            for r in rows:
                if r.config != config:
                    continue
                g = r.grade
                if g.outcome != "answered" or g.truth_class is None:
                    said["none"] += 1
                elif g.class_ok:
                    said[g.truth_class] += 1
                else:
                    said["not_change" if g.truth_class == "change" else "change"] += 1
        answered = said["change"] + said["not_change"]
        md.append(
            f"| {config} | {answered} | {said['none']} | {said['change']} | {said['not_change']} |"
        )
    md += [
        "",
        "## Training",
        "",
        "| fold | rows | seconds | final train loss |",
        "|---|---|---|---|",
    ]
    for k in range(5):
        run = json.loads((ROOT / "finetune" / "cv" / f"fold{k}" / "lora" / "run.json").read_text())
        md.append(
            f"| {k} | {run['train_rows']} | {run['train_seconds']} | {run['final_train_loss']} |"
        )
    (OUT / "readings.md").write_text("\n".join(md) + "\n")
    print("\n".join(md))


if __name__ == "__main__":
    main()
