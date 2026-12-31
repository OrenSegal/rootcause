"""The two extra things a tool-using triage can read: the commits' patches, and earlier
runs of the same workflow. History must hold only what was known when the build failed."""

import json
import subprocess
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from conftest import SCENARIOS
from mcp import Client
from typer.testing import CliRunner

from rootcause.adapters.ci_history import choose, cutoff, fetch_history, shared, signature
from rootcause.adapters.fixtures import load_case
from rootcause.adapters.github_actions import PATCH_CHARS, GhCli, RawRun, case_from_raw
from rootcause.adapters.mcp_telemetry import READ_ONLY_TOOLS, build_telemetry_server
from rootcause.composition import fetch_ci_case
from rootcause.domain.answers import Diagnosis, Outcome
from rootcause.domain.scenario import Category
from rootcause.domain.store import TelemetryStore
from rootcause.domain.telemetry import FileDiff, LogLine
from rootcause.interfaces import cli

RAW = SCENARIOS / "008-sous-shellcheck" / "raw"
REPO = "OrenSegal/sous"
HEAD = "4870121d6d"
NEW_TOOLS = {"get_diff", "failure_history"}


def past(id: int, updated: str, conclusion: str = "failure", **over: Any) -> dict[str, Any]:
    return {
        "id": id, "event": "pull_request", "conclusion": conclusion, "head_sha": f"{id:040d}",
        "head_branch": f"b{id}", "head_repository": REPO, "run_attempt": 1, "updated_at": updated,
    } | over  # fmt: skip


THIS = {"id": 1, "workflow_id": 9, "head_branch": "topic", "head_repository": REPO}
BEFORE = "2026-11-10T12:00:00Z"


def chosen(*runs: dict[str, Any]) -> list[tuple[str, int]]:
    return [(rel, r["id"]) for rel, r in choose(runs, THIS, "main", REPO, BEFORE)]


def test_a_run_updated_at_or_after_the_failure_is_never_history():
    assert chosen(
        past(2, "2026-11-10T11:59:59Z"),
        past(3, BEFORE),
        past(4, "2026-11-10T12:00:01Z"),
        # Red before the failure, re-run green after it: the re-run moved updated_at.
        past(5, "2026-11-11T09:00:00Z", "success", run_attempt=2),
    ) == [("other_branch", 2)]


def test_the_triaged_run_is_not_its_own_history():
    assert chosen(past(1, "2026-11-10T11:00:00Z")) == []


def test_relations_and_one_run_per_other_branch():
    main = {"head_branch": "main", "event": "push"}
    assert chosen(
        past(2, "2026-11-10T11:00:00Z", "success", **main),
        past(3, "2026-11-10T10:00:00Z", head_branch="topic"),
        past(4, "2026-11-10T09:00:00Z", head_branch="x"),
        past(5, "2026-11-10T08:00:00Z", head_branch="x"),
        past(6, "2026-11-10T07:00:00Z", "success"),
        past(7, "2026-11-10T06:00:00Z", head_branch="main", head_repository="fork/sous"),
        past(8, "2026-11-10T05:00:00Z", "cancelled", **main),
    ) == [("default_branch", 2), ("same_branch", 3), ("other_branch", 4), ("other_branch", 7)]


def test_the_cutoff_is_the_first_failed_job_not_the_end_of_the_run():
    jobs = [
        {"conclusion": "success", "completedAt": "2026-11-10T10:00:00Z"},
        {"conclusion": "failure", "completedAt": "2026-11-10T12:30:00Z"},
        {"conclusion": "failure", "completedAt": "2026-11-10T12:00:00Z"},
    ]
    assert cutoff({"createdAt": "x", "jobs": jobs}) == BEFORE
    assert cutoff({"createdAt": "x", "jobs": []}) == "x"


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("ERROR upload took 3.21s at line 40", "ERROR upload took 9s at line 7", True),
        ("FAILED tests/test_io.py::test_py39", "FAILED tests/test_io.py::test_py310", False),
    ],
)
def test_signatures_blank_numbers_but_not_names(a: str, b: str, same: bool):
    def sig(text: str) -> str | None:
        return signature(
            LogLine(id="l", ts=BEFORE, service="s", level="error", message=f"step: {text}")
        )

    assert (sig(a) == sig(b)) is same


@pytest.mark.parametrize(
    "text",
    ["Process completed with exit code 1.", 'File "/usr/lib/python3/runpy.py", line 1', "ERROR"],
)
def test_lines_any_failure_prints_are_no_match(text: str):
    line = LogLine(id="l", ts=BEFORE, service="s", level="error", message=f"step: {text}")
    assert signature(line) is None


# The recorded shellcheck log has no line the failure patterns know, so one is added.
ERROR_LINE = (
    "test (ubuntu-latest)\tshellcheck\t2026-10-01T00:00:00Z ##[error]"
    "FAILED tests/test_gate.py::test_denies\n"
)


def raw_run(extra: str = ERROR_LINE) -> RawRun:
    raw = RawRun.load(RAW)
    return replace(raw, failed_log=raw.failed_log + extra)


class FakeGh:
    """The recorded run, plus the endpoints the context reads."""

    def __init__(self, history: list[dict[str, Any]], fail: str = "") -> None:
        self.history, self.fail, self.calls = history, fail, []

    def __call__(self, args: list[str]) -> str:
        self.calls.append(args)
        text = " ".join(args)
        if self.fail and self.fail in text:
            raise subprocess.CalledProcessError(1, args)
        if args[:2] == ["run", "view"]:
            if "--log-failed" in args:
                return (RAW / "failed.log").read_text() + ERROR_LINE
            return (RAW / "run.json").read_text()
        commits = json.loads((RAW / "commits.json").read_text())
        if args[:2] == ["pr", "list"]:
            return json.dumps([{"number": 5}])
        if args[:2] == ["pr", "view"]:
            return json.dumps({"commits": [c | {"authors": []} for c in commits]})
        if "/workflows/9/runs" in text:
            return json.dumps(self.history)
        if "/actions/runs/" in text:
            return json.dumps(THIS | {"id": 36960431348})
        if args[1] == f"repos/{REPO}":
            return "main\n"
        sha = args[1].rsplit("/", 1)[-1]
        files = next(c["files"] for c in commits if c["oid"] == sha)
        if "patch" in args[-1]:
            files = [f | {"patch": f"@@ {f['filename']}"} for f in files]
        return json.dumps(files)


OLD = [past(2, "2020-01-01T00:00:00Z", head_branch="main", event="push")]


def test_context_records_loads_and_replays_the_same_evidence(tmp_path: Path):
    gh = FakeGh(OLD)
    case = fetch_ci_case(REPO, 36960431348, tmp_path, context=True, gh=GhCli(gh))
    (diff, *_) = case.store.get_diff(HEAD)
    assert diff.patch == f"@@ {diff.path}"
    (run,) = case.store.failure_history("default_branch")
    # The past run replays the same log, so it shows this run's own failing lines.
    assert run.compared and run.shared_failures and run.failed_jobs == ["test (ubuntu-latest)"]
    assert {diff.id, run.id} <= case.store.evidence_ids()
    out = tmp_path / case.scenario.id
    for again in (load_case(out), case_from_raw(RawRun.load(out / "raw"))):
        assert again.store.diffs == case.store.diffs
        assert again.store.history == case.store.history
    assert all("--method" not in a and "-X" not in a for a in gh.calls)


def test_no_context_means_no_extra_calls_and_no_new_fixture_files(tmp_path: Path):
    gh = FakeGh(OLD)
    case = fetch_ci_case(REPO, 36960431348, tmp_path, gh=GhCli(gh))
    assert case.store.diffs is None and case.store.history is None
    assert not any("actions" in " ".join(a) for a in gh.calls)
    names = {p.name for p in (tmp_path / case.scenario.id).rglob("*")}
    assert not names & {"diffs.json", "history.json"}


def test_history_github_will_not_list_does_not_stop_the_triage():
    raw = raw_run()
    assert fetch_history(GhCli(FakeGh(OLD, fail="/workflows/")), REPO, raw) is None


def test_an_unreadable_past_log_is_marked_not_compared():
    raw = raw_run()
    (run,) = fetch_history(GhCli(FakeGh(OLD, fail="run view 2 ")), REPO, raw) or []
    assert run["compared"] is False and run["shared_failures"] == []


def test_a_failure_with_no_line_to_match_on_is_not_called_new():
    (run,) = fetch_history(GhCli(FakeGh(OLD)), REPO, raw_run(extra="")) or []
    assert run["compared"] is False


def test_a_different_failure_shares_nothing():
    case, other = case_from_raw(raw_run()), case_from_raw(raw_run())
    assert shared(case, other)
    for line in other.store.logs:
        line.message = "step: ERROR something else entirely went wrong"
    assert shared(case, other) == []


def test_a_huge_patch_is_cut_when_fetched():
    files = [{"status": "modified", "filename": "uv.lock", "patch": "x" * (PATCH_CHARS + 1)}]
    (kept,) = GhCli(lambda _: json.dumps(files))._files(REPO, "abc", patches=True)
    assert len(kept["patch"]) == PATCH_CHARS and kept["truncated"] is True


def _diff(path: str, patch: str | None) -> FileDiff:
    return FileDiff(
        id=FileDiff.make_id("c1", path), deploy_id="c1", path=path, status="modified", patch=patch
    )


def test_files_past_the_limit_are_listed_and_marked():
    diffs = [_diff("a", "x" * 6), _diff("b", "y" * 6), _diff("c", None)]
    store = TelemetryStore([], [], [], [], diffs=diffs)
    a, b, c = store.get_diff("c1", max_chars=10)
    assert (a.truncated, b.patch, b.truncated) == (False, "yyyy", True)
    assert c.patch is None and not c.truncated
    (b,) = store.get_diff("c1", "b", max_chars=10)
    assert b.patch == "yyyyyy" and not b.truncated


async def _tools(store: TelemetryStore) -> set[str]:
    async with Client(build_telemetry_server(store)) as client:
        return {t.name for t in (await client.list_tools()).tools}


async def test_the_tools_exist_only_when_their_data_was_fetched():
    """Committed cases must offer exactly the tools their published runs had."""
    benchmark = SCENARIOS.parent / "benchmarks" / "ci" / "dev"
    for path in (SCENARIOS / "008-sous-shellcheck", next(iter(sorted(benchmark.iterdir())))):
        assert not NEW_TOOLS & await _tools(load_case(path).store)
    assert await _tools(TelemetryStore([], [], [], [], diffs=[], history=[])) >= NEW_TOOLS
    assert NEW_TOOLS <= READ_ONLY_TOOLS


async def test_get_diff_refuses_a_path_the_commit_does_not_touch():
    case = fetch_ci_case(REPO, 36960431348, context=True, gh=GhCli(FakeGh(OLD)))
    async with Client(build_telemetry_server(case.store)) as client:
        miss = await client.call_tool("get_diff", {"deploy_id": HEAD, "path": "nope.py"})
        hit = await client.call_tool("get_diff", {"deploy_id": HEAD})
    assert miss.is_error and not hit.is_error


def test_the_comment_names_a_cited_diff_and_run():
    case = fetch_ci_case(REPO, 36960431348, context=True, gh=GhCli(FakeGh(OLD)))
    assert case.store.diffs
    diff = case.store.diffs[0]
    answer = Diagnosis(
        category=Category.INFRASTRUCTURE, service="sous", summary="red on main too",
        evidence=["past-2", diff.id], recommended_action="x", confidence=0.9,
    )  # fmt: skip
    body = cli.ci_comment(case, answer, provider="anthropic", outcome=Outcome.ANSWERED)
    assert "- run 2 on `main` ended in failure before this one, with the same failing" in body
    assert f"- commit `{diff.deploy_id}` changes `{diff.path}`" in body


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (["--provider", "rules"], False),
        (["--provider", "anthropic"], True),
        (["--provider", "rules", "--context"], True),
        (["--provider", "anthropic", "--no-context"], False),
    ],
)
def test_only_a_provider_with_tools_pays_for_context(
    monkeypatch: pytest.MonkeyPatch, args: list[str], expected: bool
):
    asked: list[bool] = []

    def fetch(repo: str, run: int, record_to: Path | None, *, context: bool) -> None:
        asked.append(context)
        raise ValueError("stop here")

    monkeypatch.setattr(cli, "fetch_ci_case", fetch)
    CliRunner().invoke(cli.app, ["ci-triage", "--repo", "o/r", "--run", "1", *args])
    assert asked == [expected]
