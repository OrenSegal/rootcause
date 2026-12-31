"""Earlier runs of a failed run's workflow: has this failure been seen without the change?

Only what a responder could have known counts. A run is kept when its last update came
before the first job of the triaged run failed. GitHub moves that time when a run is
re-run, so an earlier red run that was later re-run is dropped whole: its re-run is the
very outcome the CI benchmark labels some cases with. Read-only `gh` calls.
"""

import json
import re
import subprocess
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any

from rootcause.adapters.github_actions import GhCli, RawRun, case_from_raw
from rootcause.adapters.monitor_github import default_branch
from rootcause.application.triage import failed_jobs, failing_lines
from rootcause.domain.scenario import Case
from rootcause.domain.telemetry import LogLine, PastRun, RunRelation

KEPT: dict[RunRelation, int] = {"default_branch": 5, "same_branch": 2, "other_branch": 5}
MAX_SHARED = 5
MAX_LINE_CHARS = 240
# Lines that any two failures can share: a traceback frame, a step's exit code.
GENERIC = re.compile(r"File \"|:\d+: in |exit code", re.IGNORECASE)
MIN_LETTERS = 12
# Whole numbers and durations only: `test_py39` and `test_py310` are different tests.
NUMBER = re.compile(r"(?<!\w)(?:0x[0-9a-f]+|\d+(?:\.\d+)*(?:ms|s)?)(?!\w)", re.IGNORECASE)


def _time(raw: str) -> datetime:
    return datetime.fromisoformat(raw.replace("Z", "+00:00"))


def cutoff(run: dict[str, Any]) -> str:
    """When the failure was first visible: the first failed job's end."""
    ends = [
        j["completedAt"]
        for j in run.get("jobs") or []
        if j.get("conclusion") == "failure" and j.get("completedAt")
    ]
    return min(ends, key=_time) if ends else run["createdAt"]


def signature(line: LogLine) -> str | None:
    """The line's text with numbers blanked, or None when it is too generic to match on."""
    text = line.message.split(": ", 1)[-1]
    if GENERIC.search(text) or sum(c.isalpha() for c in text) < MIN_LETTERS:
        return None
    return " ".join(NUMBER.sub("#", text).split())


def signatures(case: Case) -> dict[str, str]:
    """Signature -> the first failing line that has it."""
    out: dict[str, str] = {}
    for line in failing_lines(case.store.logs, case.store.spans):
        if (sig := signature(line)) is not None:
            out.setdefault(sig, line.message[:MAX_LINE_CHARS])
    return out


def shared(current: Case, past: Case) -> list[str]:
    """The triaged run's failing lines that the past run also shows, once each."""
    seen = signatures(past)
    return [line for sig, line in signatures(current).items() if sig in seen][:MAX_SHARED]


def choose(
    runs: Sequence[dict[str, Any]], this: dict[str, Any], default: str, repo: str, before: str
) -> list[tuple[RunRelation, dict[str, Any]]]:
    """Newest first: the default branch's last runs, green or red; this branch's last runs;
    and the last red run of each other branch, since a streak repeats one cause."""
    out: list[tuple[RunRelation, dict[str, Any]]] = []
    left = dict(KEPT)
    seen: set[int] = {this["id"]}
    branches: set[tuple[str | None, str | None]] = set()
    here = (this.get("head_repository"), this.get("head_branch"))
    for run in sorted(runs, key=lambda r: _time(r["updated_at"]), reverse=True):
        if run["id"] in seen or run["conclusion"] not in ("success", "failure"):
            continue
        seen.add(run["id"])
        if _time(run["updated_at"]) >= _time(before):
            continue
        where = (run.get("head_repository"), run.get("head_branch"))
        # A fork's pull request can come from a branch that is also called main.
        if where == (repo, default) and run["event"] != "pull_request":
            relation: RunRelation = "default_branch"
        elif where == here:
            relation = "same_branch"
        elif run["conclusion"] == "failure" and where not in branches:
            relation = "other_branch"
        else:
            continue
        if left[relation] == 0:
            continue
        left[relation] -= 1
        if relation == "other_branch":
            branches.add(where)
        out.append((relation, run))
    return out


def _list(gh: GhCli, repo: str, workflow: int, before: str, extra: str) -> list[dict[str, Any]]:
    out = gh.gh(
        [
            "api",
            f"repos/{repo}/actions/workflows/{workflow}/runs"
            f"?status=completed&created=<={before}&{extra}",
            "--jq",
            "[.workflow_runs[] | {id, event, conclusion, head_sha, head_branch, run_attempt, "
            "head_repository: .head_repository.full_name, updated_at}]",
        ]
    )
    return json.loads(out)


def _past_run(
    gh: GhCli, repo: str, current: Case, relation: RunRelation, run: dict[str, Any]
) -> PastRun:
    failed, matches, compared = [], [], True
    if run["conclusion"] == "failure":
        try:
            view, log = gh.read_run(repo, run["id"], run.get("run_attempt"))
            past = case_from_raw(RawRun(run=view, failed_log=log, commits=[]))
            failed = [j.name for j in failed_jobs(past.store.spans)]
            matches = shared(current, past)
            # With nothing to match on, on either side, no match would prove nothing.
            compared = bool(signatures(current)) and bool(past.store.logs)
        except subprocess.SubprocessError, OSError, ValueError:
            compared = False
    return PastRun(
        id=PastRun.make_id(run["id"]),
        finished_at=_time(run["updated_at"]),
        relation=relation,
        branch=run.get("head_branch") or "",
        commit=run["head_sha"][:10],
        conclusion=run["conclusion"],
        failed_jobs=failed,
        shared_failures=matches,
        compared=compared,
    )


def fetch_history(gh: GhCli, repo: str, raw: RawRun) -> list[dict[str, Any]] | None:
    """Earlier runs for `RawRun.history`, or None when GitHub would not list them: history
    is extra evidence, so its absence never stops a triage."""
    current = case_from_raw(raw)
    before = cutoff(raw.run)
    try:
        this = json.loads(
            gh.gh(
                [
                    "api",
                    f"repos/{repo}/actions/runs/{raw.run['databaseId']}",
                    "--jq",
                    "{id, workflow_id, head_branch, head_repository: .head_repository.full_name}",
                ]
            )
        )
        default = default_branch(gh, repo)
        workflow = this["workflow_id"]
        runs = _list(gh, repo, workflow, before, f"branch={default}&per_page=30")
        runs += _list(gh, repo, workflow, before, "per_page=100")
    except subprocess.SubprocessError, OSError, ValueError:
        return None
    chosen = choose(runs, this, default, repo, before)
    with ThreadPoolExecutor(max_workers=4) as pool:
        past = list(pool.map(lambda c: _past_run(gh, repo, current, *c), chosen))
    return [p.model_dump(mode="json") for p in past]
