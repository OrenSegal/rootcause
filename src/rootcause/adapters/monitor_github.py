"""Live CI failures for the online monitor, and their delayed labels, through `gh`.

A break is the first red run after a green one on the same workflow and branch, as in the
benchmark miner (scripts/mine_ci.py). Unlike the miner, a break here may still be open:
it is triaged at once and labelled on a later pass, after its branch goes green.
Read-only calls only.
"""

import json
from dataclasses import dataclass
from typing import Any

from rootcause.adapters.github_actions import Candidate, GhCli, RawRun, label
from rootcause.domain.scenario import Category, TruthClass, category_class

EVENTS = ("push", "pull_request")


@dataclass(frozen=True)
class Break:
    green: dict[str, Any] | None  # the last green run before it, if inside the window
    red: dict[str, Any]
    fixed: dict[str, Any] | None  # the next green run, once there is one
    rerun: bool = False  # the red run's own later attempt passed

    @property
    def run_id(self) -> int:
        return int(self.red["id"])


def default_branch(gh: GhCli, repo: str) -> str:
    return gh.gh(["api", f"repos/{repo}", "--jq", ".default_branch"]).strip()


def list_runs(gh: GhCli, repo: str, since: str) -> list[dict[str, Any]]:
    out = gh.gh(
        [
            "api",
            "--paginate",
            f"repos/{repo}/actions/runs?status=completed&created=>={since}&per_page=100",
            "--jq",
            ".workflow_runs[] | {id, name, event, workflow_id, conclusion, head_sha, head_branch, "
            "head_repository: .head_repository.full_name, created_at, run_attempt, html_url}",
        ]
    )
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def breaks(runs: list[dict[str, Any]], branch: str) -> list[Break]:
    """Breaks on pull-request branches and on the default branch, open or resolved. Only the
    first red run of a streak is a break: later reds share its cause."""
    out: list[Break] = []
    timelines: dict[tuple[Any, ...], list[dict[str, Any]]] = {}
    for run in runs:
        if run.get("event") not in EVENTS or run["conclusion"] not in ("success", "failure"):
            continue
        if run["event"] == "push" and run.get("head_branch") != branch:
            continue
        key = (run["workflow_id"], run.get("head_repository"), run.get("head_branch"))
        timelines.setdefault(key, []).append(run)
    for timeline in timelines.values():
        timeline.sort(key=lambda r: r["created_at"])
        last_green: dict[str, Any] | None = None
        red: dict[str, Any] | None = None
        for run in timeline:
            if run["conclusion"] == "failure":
                red = red or run
                continue
            if red is not None:
                out.append(Break(green=last_green, red=red, fixed=run))
                red = None
            elif run.get("run_attempt", 1) > 1:
                out.append(Break(green=last_green, red=run, fixed=run, rerun=True))
            last_green = run
        if red is not None:
            out.append(Break(green=last_green, red=red, fixed=None))
    return sorted(out, key=lambda b: b.red["created_at"])


def fetch(gh: GhCli, repo: str, b: Break, branch: str) -> RawRun | str:
    """The failed run as the triage saw it, or why it can't be read."""
    if b.green is not None:
        base: str | None = b.green["head_sha"]
    elif b.red.get("head_branch") != branch:
        base = branch  # a pull request's first run: everything since it left the base
    elif b.rerun:
        base = None
    else:
        return "no green run before the break inside the window"
    try:
        raw = gh.fetch(repo, b.run_id, base_sha=base, attempt=1 if b.rerun else None)
    except (ValueError, OSError) as e:
        return f"could not read the run: {e}"
    if not raw.failed_log.strip():
        return "no failed-step log (expired or job never ran)"
    return raw


@dataclass(frozen=True)
class Resolved:
    truth_class: TruthClass | None
    commit: str | None
    reason: str
    category: str | None = None


def resolve(gh: GhCli, repo: str, b: Break, raw: RawRun) -> Resolved | None:
    """The label the build's history gives, None while the break is open."""
    if b.fixed is None:
        return None
    candidate = Candidate(green=b.green, red=b.red, fixed=b.fixed, rerun=b.rerun)
    if candidate.flaky:
        fix: dict[str, Any] = {"status": "rerun", "files": [], "merges": []}
    else:
        fix = gh.fix_files(repo, b.red["head_sha"], b.fixed["head_sha"])
    if fix["status"] not in ("ahead", "rerun"):
        return Resolved(None, None, f"history {fix['status']} between red and green (force-push)")
    found = label(candidate, raw, fix["files"], fix_merged=bool(fix.get("merges")))
    if isinstance(found, str):
        return Resolved(None, None, found)
    return Resolved(
        category_class(Category(found.category)), found.guilty, found.reason, found.category
    )
