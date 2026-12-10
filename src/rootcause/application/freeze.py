"""Monthly frozen case sets from the live ledger: the only data a later change may be judged on.

The 117 held-out benchmark cases are spent for design, so a change to the rules or the brief
needs cases nobody has read. Each month, the labelled breaks of that month become a dated
set (`benchmarks/live/YYYY-MM/`) in the benchmark's case format. Once committed, a set never
changes.

Each repository goes to dev or test by a seeded hash of its name, not by a shuffle of one
month's repositories, so a repository stays on the same side in every set. A change may be
designed on dev parts; it is judged on a test part (application/loop.py).
"""

import hashlib
from collections.abc import Collection, Sequence
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from rootcause.application.monitor import Key, LiveLabel, LiveVerdict, Stamp, key
from rootcause.domain.scenario import TruthClass

# Written into every manifest. Changing either moves repositories between dev and test, so
# a new seed starts a new series of sets.
SPLIT_SEED = "rootcause-live-2026-12-09"
DEV_SHARE = 0.5

Side = Literal["dev", "test"]
# Where a live label comes from. `rerun`: a re-run of the same commit passed. `environment`:
# the miner's environment-error pattern, a copy of the `environment` rule's pattern, so it is
# not independent evidence for that rule. `fix`: the files the fix changed.
LabelSource = Literal["rerun", "environment", "fix"]

RERUN_REASON = "a rerun of the same commit passed"
ENVIRONMENT_REASONS = ("the failed log shows an environment error", "a tested workflow edit caused")


def label_source(reason: str) -> LabelSource:
    """Which labelling rule of adapters/github_actions.label gave this reason."""
    if reason == RERUN_REASON:
        return "rerun"
    if reason.startswith(ENVIRONMENT_REASONS):
        return "environment"
    return "fix"


def side(repo: str, seed: str = SPLIT_SEED, dev_share: float = DEV_SHARE) -> Side:
    digest = hashlib.sha256(f"{seed}#{repo.lower()}".encode()).digest()
    return "dev" if int.from_bytes(digest[:8], "big") / 2**64 < dev_share else "test"


def month_of(at: datetime) -> str:
    return f"{at:%Y-%m}"


def case_id(repo: str, run_id: int) -> str:
    return f"live-{repo.rsplit('/', 1)[-1].lower()}-{run_id}"


class FrozenCase(BaseModel):
    """One labelled break, as the ledger had it at the cut-off."""

    id: str
    repo: str
    run_id: int
    run_url: str
    side: Side
    failed_at: datetime
    labelled_at: datetime
    truth_class: TruthClass
    commit: str | None  # full sha of the guilty commit, for a change label
    reason: str
    label_source: LabelSource
    stamps: dict[str, Stamp | None]  # provider -> the stamp of its verdict on this break


class Unreadable(BaseModel):
    id: str
    reason: str


class Manifest(BaseModel):
    month: str
    cutoff: datetime
    seed: str
    dev_share: float
    ledger_sha256: str
    cases: list[FrozenCase]  # written, dev and test
    unreadable: list[Unreadable]  # labelled, but the run could not be read back: not in the set
    files: dict[str, str] = {}  # path inside the set -> sha256, every file but this one


def pick(
    verdicts: Sequence[LiveVerdict],
    labels: Sequence[LiveLabel],
    *,
    month: str,
    cutoff: datetime,
    exclude: Collection[Key] = (),
) -> list[FrozenCase]:
    """The breaks that failed in `month` and carry a class label at `cutoff`, minus `exclude`
    (benchmark cases and cases in earlier sets). A later label replaces an earlier one, as
    in monitor.join; a label written after the cut-off does not count."""
    latest: dict[Key, LiveLabel] = {}
    for lab in sorted(labels, key=lambda x: x.labelled_at):
        if lab.labelled_at <= cutoff:
            latest[key(lab)] = lab
    by_key: dict[Key, list[LiveVerdict]] = {}
    for v in verdicts:
        by_key.setdefault(key(v), []).append(v)
    out: list[FrozenCase] = []
    for k, lab in sorted(latest.items()):
        found = by_key.get(k)
        if lab.truth_class is None or not found or k in exclude:
            continue
        first = min(found, key=lambda v: v.triaged_at)
        if month_of(first.failed_at) != month:
            continue
        out.append(
            FrozenCase(
                id=case_id(*k), repo=k[0], run_id=k[1], run_url=first.run_url, side=side(k[0]),
                failed_at=first.failed_at, labelled_at=lab.labelled_at,
                truth_class=lab.truth_class, commit=lab.commit, reason=lab.reason,
                label_source=label_source(lab.reason),
                stamps={v.provider: v.stamp for v in found},
            )
        )  # fmt: skip
    return out
