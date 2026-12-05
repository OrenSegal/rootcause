"""The free baselines quoted in the README and docs/ci-benchmark.md come from
scripts/ci_baselines.py, so a change to labels.csv that moves them fails here."""

import csv
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
path = ROOT / "scripts" / "ci_baselines.py"
spec = importlib.util.spec_from_file_location(path.stem, path)
assert spec and spec.loader
baselines = importlib.util.module_from_spec(spec)
spec.loader.exec_module(baselines)


def test_the_quoted_test_split_baselines():
    with (ROOT / "benchmarks" / "ci" / "labels.csv").open() as f:
        rows = [r for r in csv.DictReader(f) if r["split"] == "test"]
    table = baselines.table(rows)
    assert "| head commit | 94% (74 of 79) | 0% (0 of 38) | 47% | 63% |" in table
    assert "| commit-count rule | 92% (73 of 79) | 39% (15 of 38) | 66% | 75% |" in table
