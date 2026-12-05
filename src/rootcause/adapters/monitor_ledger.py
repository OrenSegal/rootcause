"""The monitor's ledger: one JSON object per line, appended, never rewritten.

A later row for the same run replaces an earlier one when read (application/monitor.join),
so a re-label or a re-triage is a new line, and the file is its own audit trail.
"""

import gzip
import json
from collections.abc import Iterable
from pathlib import Path

from rootcause.adapters.github_actions import RawRun
from rootcause.application.monitor import LiveLabel, LiveReview, LiveVerdict

KINDS = ("verdict", "label", "review")


def _rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for n, line in enumerate(path.read_text().splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if row.get("kind") not in KINDS:
            raise ValueError(f"{path}:{n}: unknown row kind {row.get('kind')!r}")
        out.append(row)
    return out


def read(path: Path) -> tuple[list[LiveVerdict], list[LiveLabel]]:
    rows = _rows(path)
    verdicts = [LiveVerdict.model_validate(r) for r in rows if r["kind"] == "verdict"]
    labels = [LiveLabel.model_validate(r) for r in rows if r["kind"] == "label"]
    return verdicts, labels


def read_reviews(path: Path) -> list[LiveReview]:
    """The human reviews in the ledger, in the order they were written."""
    return [LiveReview.model_validate(r) for r in _rows(path) if r["kind"] == "review"]


def append(path: Path, rows: Iterable[LiveVerdict | LiveLabel | LiveReview]) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with path.open("a") as f:
        for row in rows:
            f.write(row.model_dump_json() + "\n")
            n += 1
    return n


# The failed run as the triage read it, kept next to the ledger so that a reviewed case can
# be promoted into the benchmark after GitHub has expired the log (90 days by default).
RAW_FILES = ("run.json", "commits.json")


def raw_path(raw_dir: Path, repo: str, run_id: int) -> Path:
    return raw_dir / repo.replace("/", "__") / str(run_id)


def save_raw(raw_dir: Path, repo: str, run_id: int, raw: RawRun) -> Path:
    out = raw_path(raw_dir, repo, run_id)
    out.mkdir(parents=True, exist_ok=True)
    (out / "run.json").write_text(json.dumps(raw.run))
    (out / "commits.json").write_text(json.dumps(raw.commits))
    log = gzip.compress(raw.failed_log.encode(), compresslevel=9, mtime=0)
    (out / "failed.log.gz").write_bytes(log)
    return out


def load_raw(raw_dir: Path, repo: str, run_id: int) -> RawRun | None:
    src = raw_path(raw_dir, repo, run_id)
    if not all((src / name).is_file() for name in (*RAW_FILES, "failed.log.gz")):
        return None
    return RawRun(
        run=json.loads((src / "run.json").read_text()),
        failed_log=gzip.decompress((src / "failed.log.gz").read_bytes()).decode(),
        commits=json.loads((src / "commits.json").read_text()),
    )
