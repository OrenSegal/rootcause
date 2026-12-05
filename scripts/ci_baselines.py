"""The two free baselines of the CI benchmark, from labels.csv alone, on one split.

    uv run python scripts/ci_baselines.py --split test

- head commit: always "change", blame the newest commit under test.
- commit-count rule: "not_change" when more than one commit is under test, otherwise
  blame the newest commit. It reads no log line; it scores only through the leak that
  not_change cases more often have several commits under test.

Prints accuracy on each class, their mean (balanced accuracy) and raw accuracy, so the
README and docs/ci-benchmark.md can quote either number with its source.
"""

import argparse
import csv
from pathlib import Path

LABELS = Path(__file__).resolve().parent.parent / "benchmarks" / "ci" / "labels.csv"


def head_commit(row: dict[str, str]) -> bool:
    return row["class"] == "change" and row["guilty_commit"].startswith(row["head_commit"][:7])


def commit_count(row: dict[str, str]) -> bool:
    if int(row["commits_under_test"]) > 1:
        return row["class"] == "not_change"
    return head_commit(row)


def table(rows: list[dict[str, str]]) -> str:
    lines = [
        "| baseline | change | not_change | balanced | raw |",
        "|---|---|---|---|---|",
    ]
    for name, rule in [("head commit", head_commit), ("commit-count rule", commit_count)]:
        by: dict[str, list[bool]] = {"change": [], "not_change": []}
        for r in rows:
            by[r["class"]].append(rule(r))
        rate = {c: sum(v) / len(v) for c, v in by.items()}
        raw = sum(sum(v) for v in by.values()) / len(rows)
        lines.append(
            f"| {name} | {rate['change']:.0%} ({sum(by['change'])} of {len(by['change'])}) "
            f"| {rate['not_change']:.0%} ({sum(by['not_change'])} of {len(by['not_change'])}) "
            f"| {(rate['change'] + rate['not_change']) / 2:.0%} | {raw:.0%} |"
        )
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--split", default="test", choices=["dev", "test"])
    split = parser.parse_args().split
    with LABELS.open() as f:
        rows = [r for r in csv.DictReader(f) if r["split"] == split]
    print(f"{split}: {len(rows)} cases")
    print(table(rows))
