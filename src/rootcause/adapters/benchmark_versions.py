"""Candidates and frozen versions of the CI benchmark on disk (docs/flywheel.md).

Layout under benchmarks/ci/:

- `candidates/verdicts.csv`: one row per human review, in the columns of
  `benchmarks/ci/verdicts.csv`. `candidates/<case_id>/` holds the scenario of each
  promoted case, and `candidates/provenance/<case_id>/` the raw run it came from.
- `v{N}/manifest.json`: every case of version N with its split, repository, class, path
  and content hash. `v{N}/cases/` holds the cases first frozen in version N, moved there
  from `candidates/`. `v{N}/verdicts.csv` keeps the review rows considered for version N,
  and `v{N}/excluded.csv` says why a row did not go in.

The 168 cases of the first freeze stay in `dev/` and `test/`; version 1 refers to them
by path, with dev as the train split and test as the held-out split. No case is copied:
the manifest hash pins each case directory, and `materialize` refuses a case whose bytes
changed.
"""

import csv
import gzip
import json
import shutil
import subprocess
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path

from rootcause.adapters.fixtures import LOGS, SCENARIO_FILE, load_scenario, write_case
from rootcause.adapters.github_actions import RawRun
from rootcause.application.flywheel import (
    Manifest,
    PoolCase,
    Split,
    VersionError,
    check_frozen,
    plan_version,
    tree_hash,
)
from rootcause.domain.scenario import Case, category_class

VERDICT_FIELDS = [
    "case_id", "repo", "round", "verdict", "duplicate_of", "table_class", "table_category",
    "table_commit", "label_source", "note",
]  # fmt: skip
MANIFEST = "manifest.json"
CANDIDATES = "candidates"
SEED_SPLITS: dict[str, Split] = {"dev": "train", "test": "heldout"}


def case_hash(case_dir: Path) -> str:
    files = sorted(p for p in case_dir.rglob("*") if p.is_file())
    return tree_hash((p.relative_to(case_dir).as_posix(), p.read_bytes()) for p in files)


# --- candidates -----------------------------------------------------------------------


def read_rows(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def write_rows(path: Path, rows: Iterable[dict[str, str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=VERDICT_FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def append_row(path: Path, row: dict[str, str]) -> None:
    """Add a review row. A later review of the same case replaces the earlier row."""
    rows = [r for r in read_rows(path) if r["case_id"] != row["case_id"]]
    write_rows(path, [*rows, row])


def write_candidate(candidates: Path, case: Case, raw: RawRun) -> Path:
    """The case as a scenario directory in the frozen format: logs gzipped with a fixed
    mtime, so the same case always has the same bytes and the same hash."""
    out = candidates / case.scenario.id
    shutil.rmtree(out, ignore_errors=True)
    write_case(case, out)
    logs = (out / LOGS).read_bytes()
    (out / f"{LOGS}.gz").write_bytes(gzip.compress(logs, compresslevel=9, mtime=0))
    (out / LOGS).unlink()
    prov = candidates / "provenance" / case.scenario.id
    prov.mkdir(parents=True, exist_ok=True)
    run = json.dumps(raw.run).encode()
    (prov / "run.json.gz").write_bytes(gzip.compress(run, compresslevel=9, mtime=0))
    (prov / "commits.json").write_text(json.dumps(raw.commits, indent=2) + "\n")
    return out


def remove_candidate(candidates: Path, case_id: str) -> None:
    shutil.rmtree(candidates / case_id, ignore_errors=True)
    shutil.rmtree(candidates / "provenance" / case_id, ignore_errors=True)


# --- versions ----------------------------------------------------------------------------


def versions(bench: Path) -> list[int]:
    found = [p.parent.name for p in bench.glob(f"v*/{MANIFEST}")]
    return sorted(int(n[1:]) for n in found if n[1:].isdigit())


def read_manifest(bench: Path, version: int | None = None) -> Manifest | None:
    """Version `version`, or the latest. None when no version is frozen yet."""
    known = versions(bench)
    if not known:
        return None
    n = known[-1] if version is None else version
    path = bench / f"v{n}" / MANIFEST
    if not path.exists():
        raise VersionError(f"no version {n}; frozen versions: {known}")
    return Manifest.model_validate_json(path.read_text())


def _seed_pool(bench: Path, root: Path) -> list[PoolCase]:
    """The first freeze's cases, with dev as train and test as held-out."""
    with (bench / "labels.csv").open(newline="") as f:
        labels = {r["id"]: r for r in csv.DictReader(f)}
    pool: list[PoolCase] = []
    for folder, split in SEED_SPLITS.items():
        for case_dir in sorted(p.parent for p in (bench / folder).glob(f"*/{SCENARIO_FILE}")):
            row = labels.get(case_dir.name)
            if row is None:
                raise VersionError(f"{case_dir.name} has no row in labels.csv")
            pool.append(
                PoolCase.model_validate(
                    {
                        "id": case_dir.name,
                        "repo": row["repo"],
                        "truth_class": row["class"],
                        "path": case_dir.relative_to(root).as_posix(),
                        "sha256": case_hash(case_dir),
                        "split": split,
                    }
                )
            )
    return pool


def has_label(row: dict[str, str]) -> bool:
    """As scripts/freeze_ci_benchmark.py: the review called the label right, or stated one."""
    return row["verdict"] == "right" or row["label_source"] == "review"


def freeze_version(
    bench: Path, root: Path, *, train_repos: Iterable[str] = (), dry_run: bool = False
) -> tuple[Manifest, list[tuple[str, str]]]:
    """Freeze the next version from the latest one and the reviewed candidates. Returns the
    manifest and the (case id, reason) of each candidate row left out. With `dry_run`,
    nothing is written or moved."""
    previous = read_manifest(bench)
    number = previous.version + 1 if previous else 1
    out = bench / f"v{number}"
    if out.exists() and not dry_run:
        raise VersionError(f"{out} exists; a frozen version is never rewritten")
    if previous is not None:
        changed = [
            c.id for c in previous.cases if case_hash(root / c.path) != c.sha256
        ]  # a frozen case edited in place
        if changed:
            raise VersionError(f"frozen cases changed since version {previous.version}: {changed}")
    known_ids = {c.id for c in previous.cases} if previous else set()
    new: list[PoolCase] = [] if previous else _seed_pool(bench, root)
    known_ids |= {c.id for c in new}
    known_runs = {i.rsplit("-", 1)[-1] for i in known_ids}
    cand_dir = bench / CANDIDATES
    rows = read_rows(cand_dir / "verdicts.csv")
    excluded: list[tuple[str, str]] = []
    promoted: list[tuple[PoolCase, Path]] = []
    for row in rows:
        cid = row["case_id"]
        src = cand_dir / cid
        if not has_label(row):
            excluded.append((cid, f"verdict {row['verdict']}"))
        elif cid in known_ids or cid.rsplit("-", 1)[-1] in known_runs:
            excluded.append((cid, "already in the benchmark"))
        elif not (src / SCENARIO_FILE).exists():
            excluded.append((cid, "no scenario directory"))
        else:
            truth = load_scenario(src).truth
            if truth is None:
                excluded.append((cid, "scenario has no truth"))
                continue
            dst = out / "cases" / cid
            promoted.append(
                (
                    PoolCase(
                        id=cid,
                        repo=row["repo"],
                        truth_class=category_class(truth.category),
                        path=dst.relative_to(root).as_posix(),
                        sha256=case_hash(src),
                    ),
                    src,
                )
            )
    manifest = plan_version(previous, [*new, *(p for p, _ in promoted)], train_repos=train_repos)
    if previous is not None and (problems := check_frozen(previous, manifest)):
        raise VersionError("; ".join(problems))
    if dry_run:
        return manifest, excluded
    out.mkdir(parents=True)
    for case, src in promoted:
        (root / case.path).parent.mkdir(parents=True, exist_ok=True)
        shutil.move(src, root / case.path)
        prov = cand_dir / "provenance" / case.id
        if prov.exists():
            (out / "provenance").mkdir(exist_ok=True)
            shutil.move(prov, out / "provenance" / case.id)
    write_rows(out / "verdicts.csv", rows)
    with (out / "excluded.csv").open("w", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(["case_id", "reason"])
        w.writerows(sorted(excluded))
    (out / MANIFEST).write_text(manifest.model_dump_json(indent=2) + "\n")
    write_rows(cand_dir / "verdicts.csv", [])
    return manifest, excluded


def materialize(manifest: Manifest, split: Split, root: Path, out: Path) -> list[Path]:
    """One directory per case of `split`, as symlinks under `out`, so `rootcause sweep`
    can read the split as a scenarios directory. Refuses a case whose bytes changed."""
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    made = []
    for c in manifest.split(split):
        src = (root / c.path).resolve()
        if case_hash(src) != c.sha256:
            raise VersionError(f"{c.id} changed since version {manifest.version} froze it")
        link = out / c.id
        link.symlink_to(src, target_is_directory=True)
        made.append(link)
    return made


# --- dates and membership, for `rootcause agreement` -------------------------------------


def version_of(bench: Path, case_ids: Iterable[str]) -> int:
    """The first frozen version whose manifest holds every one of these cases: the version
    a sweep over them measured. Raises VersionError when no version holds them all."""
    wanted = set(case_ids)
    for n in versions(bench):
        manifest = read_manifest(bench, n)
        assert manifest is not None
        if wanted <= {c.id for c in manifest.cases}:
            return n
    raise VersionError(
        f"no frozen version under {bench} holds all {len(wanted)} cases; "
        f"frozen versions: {versions(bench)}"
    )


def frozen_at(bench: Path, version: int) -> datetime:
    """When version N was frozen: the commit date of the commit that added its manifest.
    The manifest itself has no date. Raises VersionError when git does not know the file
    (not committed yet, or not a git checkout); pass the date by hand then."""
    path = bench / f"v{version}" / MANIFEST
    if not path.exists():
        raise VersionError(f"no version {version}; frozen versions: {versions(bench)}")
    out = subprocess.run(
        ["git", "log", "--diff-filter=A", "--format=%cI", "--", path.name],
        cwd=path.parent,
        capture_output=True,
        text=True,
        check=False,
    )
    dates = out.stdout.split()
    if out.returncode or not dates:
        raise VersionError(f"git has no commit that adds {path}; give its freeze date by hand")
    return datetime.fromisoformat(dates[-1])
