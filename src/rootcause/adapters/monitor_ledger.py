"""The monitor's ledger: one JSON object per line, appended, never rewritten.

A later row for the same run replaces an earlier one when read (application/monitor.join),
so a re-label or a re-triage is a new line, and the file is its own audit trail.
"""

import json
from collections.abc import Iterable
from pathlib import Path

from rootcause.application.canary import CanaryRow
from rootcause.application.monitor import LiveLabel, LiveVerdict


def read(path: Path) -> tuple[list[LiveVerdict], list[LiveLabel]]:
    verdicts: list[LiveVerdict] = []
    labels: list[LiveLabel] = []
    if not path.exists():
        return verdicts, labels
    for n, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("kind") == "verdict":
            verdicts.append(LiveVerdict.model_validate(row))
        elif row.get("kind") == "label":
            labels.append(LiveLabel.model_validate(row))
        elif row.get("kind") == "canary":
            continue  # known-answer runs: read_canaries, never live numbers
        else:
            raise ValueError(f"{path}:{n}: unknown row kind {row.get('kind')!r}")
    return verdicts, labels


def read_canaries(path: Path) -> list[CanaryRow]:
    if not path.exists():
        return []
    rows = (json.loads(line) for line in path.read_text().splitlines() if line.strip())
    return [CanaryRow.model_validate(r) for r in rows if r.get("kind") == "canary"]


def append(path: Path, rows: Iterable[LiveVerdict | LiveLabel | CanaryRow]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open("a") as f:
        for row in rows:
            f.write(row.model_dump_json() + "\n")
            n += 1
    return n
