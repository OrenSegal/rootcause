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
import random
import re
import subprocess
from collections import Counter
from math import comb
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


def sign_p(b: int, a: int) -> float:
    """Exact two-sided sign-test p-value on the cases where the two sides disagree."""
    n, k = a + b, min(a, b)
    return 1.0 if n == 0 else min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2**n)


def holm(ps: list[float]) -> list[float]:
    order = sorted(range(len(ps)), key=ps.__getitem__)
    out, running = [0.0] * len(ps), 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (len(ps) - rank) * ps[i]))
        out[i] = running
    return out


def balanced(rows: dict[str, tuple[str, bool]], cases: list[str]) -> float:
    rates = []
    for cls in ("change", "not_change"):
        got = [rows[c][1] for c in cases if rows[c][0] == cls]
        rates.append(sum(got) / len(got))
    return sum(rates) / 2


def balanced_gap(a: str, b: str, keep: set[str] | None, label: str, draws: int = 10_000) -> str:
    """The registered primary metric: balanced accuracy, paired, with a bootstrap that
    resamples cases within each class (the same draw for both sides). Seed fixed."""
    load = lambda n: {  # noqa: E731
        r["case"]: (r["truth_class"], r["passed"])
        for r in map(json.loads, (OUT / f"{n}.jsonl").read_text().splitlines())
    }
    ra, rb = load(a), load(b)
    cases = sorted(c for c in ra if keep is None or c in keep)
    by = {k: [c for c in cases if ra[c][0] == k] for k in ("change", "not_change")}
    rng = random.Random(20261204)
    gaps = []
    for _ in range(draws):
        s = [rng.choice(by[k]) for k in by for _ in by[k]]
        gaps.append(balanced(rb, s) - balanced(ra, s))
    gaps.sort()
    lo, hi = gaps[int(0.025 * draws)], gaps[int(0.975 * draws) - 1]
    ba, bb = balanced(ra, cases), balanced(rb, cases)
    return (f"| {a} | {b} | {label} ({len(cases)}) | {100 * ba:.1f}% | {100 * bb:.1f}% | "
            f"{100 * (bb - ba):+.1f} ({100 * lo:+.1f} to {100 * hi:+.1f}) |")  # fmt: skip


def diff(a: str, b: str, *extra: str) -> str:
    out = subprocess.run(
        ["uv", "run", "rootcause", "diff", str(OUT / f"{a}.jsonl"), str(OUT / f"{b}.jsonl"),
         *extra],
        capture_output=True, text=True, cwd=ROOT,
    )  # fmt: skip
    return (out.stdout or out.stderr).replace(f"{ROOT}/", "")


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
    signs: list[tuple[str, int, int]] = []
    for title, a, b, extra in readings:
        out = diff(a, b, *extra).strip()
        md += [f"## {title}", "", out, ""]
        m = re.search(r"B better on (\d+) cases, A better on (\d+)", out)
        if m:
            signs.append((title, int(m[1]), int(m[2])))

    # D4: the first reading is the only primary one. The others are secondary, so they are
    # corrected together (Holm), and none of them can turn a primary null into a finding.
    secondary = signs[1:]
    adjusted = holm([sign_p(b, a) for _, b, a in secondary])
    md += ["## Secondary readings, Holm-corrected", "",
           "| reading | B better | A better | p | Holm p |", "|---|---|---|---|---|"]  # fmt: skip
    for (title, b, a), q in zip(secondary, adjusted, strict=True):
        md.append(f"| {title} | {b} | {a} | {sign_p(b, a):.2g} | {q:.2g} |")
    md.append("")

    singles = set(Path(single).read_text().split())
    md += ["## Balanced accuracy (the registered primary metric)", "",
           "Paired gap B minus A, 95% interval from 10,000 draws that resample cases "
           "within each class.", "",
           "| A | B | cases | A | B | gap, B minus A |", "|---|---|---|---|---|---|"]  # fmt: skip
    for a, b, keep in [
        ("qwen-base", "qwen-cv", None),
        ("qwen-base", "qwen-cv", singles),
        ("heuristic", "qwen-cv", None),
        ("heuristic", "qwen-cv", singles),
        ("commit-count", "qwen-cv", None),
        ("commit-count", "qwen-cv", singles),
    ]:
        md.append(balanced_gap(a, b, keep, "single-commit" if keep else "all"))
    md.append("")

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
