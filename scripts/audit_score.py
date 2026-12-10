"""Score the blind label audit against the benchmark labels.

    uv run python scripts/audit_score.py audit/filled.csv --out audit/result.md

Reports, as pre-registered in audit/PREREGISTRATION.md:

- Cohen's kappa on class over all audited cases, with "unsure" kept as its own
  category (so it counts against agreement), and a 95% bootstrap interval over cases;
- the same kappa on the cases the auditor did not mark unsure, with its n;
- commit agreement on the cases both the auditor and the benchmark call change;
- every disagreement as a table, for a second review.

Also, not pre-registered and with no decision rule: the confusion table of auditor class
against benchmark class, and agreement split by the benchmark label's source (rerun,
review, rule). The rerun-labelled cases are all not_change, so kappa is undefined there;
raw agreement is the figure for each source.
"""

import argparse
import csv
import random
import statistics
from collections import Counter
from collections.abc import Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LABELS = ROOT / "benchmarks" / "ci" / "labels.csv"
CLASSES = ("change", "not_change", "unsure")
SEED = 0
DRAWS = 10_000


def kappa(pairs: Sequence[tuple[str, str]]) -> float | None:
    """Cohen's kappa for two raters over the categories that appear. None when it is
    undefined (no cases, or both raters always give the same single category)."""
    n = len(pairs)
    if not n:
        return None
    observed = sum(a == b for a, b in pairs) / n
    left, right = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    expected = sum(left[c] * right[c] for c in set(left) | set(right)) / n**2
    if expected == 1:
        return None
    return (observed - expected) / (1 - expected)


def bootstrap(
    pairs: Sequence[tuple[str, str]], draws: int = DRAWS, seed: int = SEED
) -> tuple[float | None, float | None]:
    rng = random.Random(seed)
    values = []
    for _ in range(draws):
        sample = [pairs[rng.randrange(len(pairs))] for _ in pairs]
        k = kappa(sample)
        if k is not None:
            values.append(k)
    if not values:
        return None, None
    values.sort()
    return values[int(0.025 * len(values))], values[min(len(values) - 1, int(0.975 * len(values)))]


def verdict(k: float | None, low: float | None) -> str:
    if k is None:
        return "undefined"
    if k >= 0.8:
        return "reliable (kappa >= 0.8)"
    if k < 0.6:
        return "below 0.6: the benchmark labels need a second review before any new claim"
    return "between 0.6 and 0.8: moderate; report it next to every claim"


def score(filled: Path, labels: Path = LABELS) -> str:
    with labels.open() as f:
        truth = {r["id"]: r for r in csv.DictReader(f)}
    with filled.open() as f:
        rows = [r for r in csv.DictReader(f) if r["case_id"].strip()]
    problems = [r["case_id"] for r in rows if r["class"].strip() not in CLASSES]
    if problems:
        raise SystemExit(f"class must be one of {CLASSES}: {', '.join(problems)}")
    unknown = [r["case_id"] for r in rows if r["case_id"] not in truth]
    if unknown:
        raise SystemExit(f"not benchmark cases: {', '.join(unknown)}")
    pairs = [(r["class"].strip(), truth[r["case_id"]]["class"]) for r in rows]
    k = kappa(pairs)
    lo, hi = bootstrap(pairs) if pairs else (None, None)
    sure = [(a, b) for a, b in pairs if a != "unsure"]
    k_sure = kappa(sure)
    both_change = [
        r
        for r in rows
        if r["class"].strip() == "change" and truth[r["case_id"]]["class"] == "change"
    ]
    commit_ok = [
        r
        for r in both_change
        if len(r["guilty_commit"].strip()) >= 7
        and truth[r["case_id"]]["guilty_commit"].startswith(r["guilty_commit"].strip()[:10])
    ]
    minutes = [float(r["minutes"]) for r in rows if r.get("minutes", "").strip()]

    def f(x: float | None) -> str:
        return f"{x:.2f}" if x is not None else "n/a"

    lines = [
        "# Label audit result",
        "",
        f"Cases audited: {len(rows)}. Unsure: {sum(a == 'unsure' for a, _ in pairs)}.",
        "",
        "| reading | value |",
        "|---|---|",
        f"| Cohen's kappa on class, unsure kept (n = {len(pairs)}) | {f(k)} "
        f"(95% bootstrap CI {f(lo)} to {f(hi)}) |",
        f"| Cohen's kappa on class, unsure left out (n = {len(sure)}) | {f(k_sure)} |",
        f"| Raw agreement on class | {sum(a == b for a, b in pairs)} of {len(pairs)} |",
        f"| Commit agreement where both say change | {len(commit_ok)} of {len(both_change)} |",
        f"| Median minutes per case | {statistics.median(minutes) if minutes else 'n/a'} |",
        "",
        f"**Decision (pre-registered):** {verdict(k, lo)}.",
        "",
        "## Disagreements",
        "",
        "| case | auditor class | benchmark class | auditor commit | benchmark commit |",
        "|---|---|---|---|---|",
    ]
    for r in rows:
        t = truth[r["case_id"]]
        cls, commit = r["class"].strip(), r["guilty_commit"].strip()
        wrong_commit = cls == "change" == t["class"] and r not in commit_ok
        if cls != t["class"] or wrong_commit:
            lines.append(
                f"| {r['case_id']} | {cls} | {t['class']} | {commit or '-'} "
                f"| {t['guilty_commit'] or '-'} |"
            )
    lines += [
        "",
        "## Not pre-registered: confusion table",
        "",
        "Rows are the auditor's class, columns the benchmark class.",
        "",
        "| auditor \\ benchmark | change | not_change |",
        "|---|---|---|",
    ]
    cells = Counter(pairs)
    for a in CLASSES:
        lines.append(f"| {a} | {cells[(a, 'change')]} | {cells[(a, 'not_change')]} |")
    lines += [
        "",
        "## Not pre-registered: agreement by label source",
        "",
        "| label source | n | raw agreement | kappa |",
        "|---|---|---|---|",
    ]
    for source in sorted({truth[r["case_id"]]["label_source"] for r in rows}):
        sub = [
            p
            for r, p in zip(rows, pairs, strict=True)
            if truth[r["case_id"]]["label_source"] == source
        ]
        agree = sum(a == b for a, b in sub)
        lines.append(f"| {source} | {len(sub)} | {agree} of {len(sub)} | {f(kappa(sub))} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("filled", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    body = score(args.filled)
    if args.out:
        args.out.write_text(body)
    print(body)
