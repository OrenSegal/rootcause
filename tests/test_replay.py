"""Harness replay (docs/harness-replay.md): oracle, scoring, ledger, sealed tree, runner.
No model is called: the `claude -p` call is a fake."""

import json
import subprocess
from pathlib import Path

import pytest

from rootcause.adapters import replay_worktree as rw
from rootcause.application.diff import compare
from rootcause.application.replay import (
    LedgerEntry,
    cost_summary,
    counts,
    estimate,
    may_call,
    oracle_verdict,
    to_records,
)
from rootcause.domain.replay import ReplayCase, ReplayRun, Signature

PILOT = Path(__file__).parent.parent / "benchmarks" / "harness" / "pilot"


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def _commit(repo: Path, name: str, text: str) -> str:
    (repo / name).write_text(text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", name)
    return _git(repo, "rev-parse", "HEAD")


@pytest.fixture
def history(tmp_path):
    """start -> fail -> fix on main, plus a side branch from start."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    start = _commit(repo, "a.py", "x = 1\n")
    fail = _commit(repo, "b.py", "y = undefined\n")
    fix = _commit(repo, "b.py", "y = 2\n")
    _git(repo, "tag", "v1")
    return repo, start, fail, fix


def _case(start: str, fail: str, fix: str, **kw) -> ReplayCase:
    fields = {
        "id": "c1",
        "repo": "o/r",
        "stack": "python",
        "kind": "static-check",
        "source": "test",
        "start_commit": start,
        "fail_commit": fail,
        "fix_commit": fix,
        "task_prompt": "do it",
        "prompt_source": "commit",
        "signature": Signature(run="grep -rq undefined --include=*.py ."),
    }
    return ReplayCase.model_validate(fields | kw)


# --- application --------------------------------------------------------------------------


def test_oracle_admits_only_a_signature_that_separates_the_patches():
    assert oracle_verdict(0, 1) == "killed"
    assert oracle_verdict(1, 1) == "survived"
    assert oracle_verdict(0, 0) == "inconclusive"
    assert oracle_verdict(None, 1) == "not run"


def test_the_ledger_stops_before_either_limit():
    done = [LedgerEntry(run_id=str(i), cost_usd=1.0, done=True) for i in range(3)]
    assert may_call(done, max_calls=4, max_usd=30, cap_usd=2)
    assert not may_call(done, max_calls=3, max_usd=30, cap_usd=2)
    assert not may_call(done, max_calls=16, max_usd=4.5, cap_usd=2)
    # A call still running counts at its whole cap.
    running = [LedgerEntry(run_id="r")]
    assert not may_call(running, max_calls=16, max_usd=3.9, cap_usd=2)


def _run(case: str, arm, sig: int, **kw) -> ReplayRun:
    return ReplayRun(
        case=case,
        arm=arm,
        cost_usd=kw.pop("cost", 0.5),
        duration_s=kw.pop("dur", 120.0),
        signature_exit=sig,
        diff_lines=kw.pop("diff", 10),
        **kw,
    )


def test_a_run_passes_only_when_the_failure_is_gone_and_the_task_is_done():
    runs = [
        _run("a", "off", 0),  # red
        _run("b", "off", 1),  # green
        _run("c", "off", 1, diff=0),  # did nothing
        _run("d", "off", 1, task_check_exit=1),  # task check failed
        _run("e", "off", 1, is_error=True, stop="error_max_budget_usd"),  # budget cap
    ]
    recs = {r.case: r for r in to_records(runs, "off")}
    assert [c for c, r in recs.items() if r.passed] == ["b"]
    assert recs["e"].error and recs["e"].cost == 0.5
    off, *_, full = counts(runs)
    assert (off.red, off.green, off.no_task, off.errors) == (1, 1, 2, 1)
    assert full.runs == 0


def test_paired_records_feed_diff_compare():
    runs = [_run(c, "off", 0) for c in "abc"] + [_run(c, "full", 1) for c in "abc"]
    rep = compare(("off", to_records(runs, "off")), ("full", to_records(runs, "full")))
    assert rep.cases == 3 and rep.verdict == "no_difference"  # 3 cases cannot reach p < 0.05


def test_cost_summary_and_estimate():
    s = cost_summary(
        [_run("a", "off", 0, cost=1.0, dur=60), _run("b", "off", 0, cost=3.0, dur=180)]
    )
    assert (s.total_usd, s.mean_usd, s.max_usd, s.mean_min, s.max_min) == (4.0, 2.0, 3.0, 2.0, 3.0)
    assert estimate(runs=216, usd_per_run=1.0, min_per_run=5.0, parallel=4) == (216.0, 4.5)


# --- sealed tree and arms -----------------------------------------------------------------


def test_the_sealed_tree_holds_no_later_history_and_no_github_remote(history, tmp_path):
    repo, start, fail, fix = history
    tree = rw.seal_tree(repo, _case(start, fail, fix), tmp_path / "run")
    assert _git(tree, "rev-parse", "HEAD") == start
    assert rw.later_commits(tree, start, {}) == []
    assert not rw._has(tree, fail) and not rw._has(tree, fix)
    assert _git(tree, "tag", "-l") == ""
    assert _git(tree, "remote", "get-url", "origin") == str(tmp_path / "run" / "origin.git")


def test_a_case_ref_survives_the_seal(history, tmp_path):
    repo, start, fail, fix = history
    _git(repo, "checkout", "-q", "-b", "side", start)
    side = _commit(repo, "c.py", "z = 3\n")
    tree = rw.seal_tree(repo, _case(start, fail, fix, refs={"side": side}), tmp_path / "run")
    assert _git(tree, "rev-parse", "side") == side
    assert rw.later_commits(tree, start, {"side": side}) == []


def test_arms_strip_or_write_the_harness(history, tmp_path):
    repo, start, fail, fix = history
    tree = rw.seal_tree(repo, _case(start, fail, fix), tmp_path / "run")
    (tree / "CLAUDE.md").write_text("old rules")
    harness = {"CLAUDE.md": b"rules", ".claude/hooks/fast-gates.sh": b"#!/bin/sh\n"}
    base_off = rw.write_arm(tree, "off", harness)
    assert not (tree / "CLAUDE.md").exists() and base_off == start
    rw.write_arm(tree, "full", harness)
    assert (tree / "CLAUDE.md").read_text() == "rules"
    assert (tree / ".claude/hooks/fast-gates.sh").stat().st_mode & 0o111


def test_r1_writes_the_hook_alone_and_r2_the_gates_section_alone(history, tmp_path):
    repo, start, fail, fix = history
    md = b"# CLAUDE.md\n\nIntro.\n\n## Gates\n\nRun ruff.\n\n## Layers\n\nOther rule.\n"
    harness = {
        "CLAUDE.md": md,
        ".claude/settings.json": b"{}",
        ".claude/hooks/fast-gates.sh": b"#!/bin/sh\n",
        ".brigade/config.yaml": b"stacks: {}\n",
    }
    r1 = rw.seal_tree(repo, _case(start, fail, fix), tmp_path / "r1")
    rw.write_arm(r1, "r1", harness)
    assert (r1 / ".claude/hooks/fast-gates.sh").exists() and not (r1 / "CLAUDE.md").exists()
    r2 = rw.seal_tree(repo, _case(start, fail, fix), tmp_path / "r2")
    rw.write_arm(r2, "r2", harness)
    assert not (r2 / ".claude").exists()
    text = (r2 / "CLAUDE.md").read_text()
    assert "Run ruff." in text and "Other rule." not in text and "Intro." not in text
    assert rw.gates_section(b"# T\n\nno gates\n") == b""


def test_a_control_case_is_killed_by_its_empty_bad_patch(history, tmp_path):
    """A control's bad patch is empty (the task not done) and its signature is red until
    the task is done and green; the good patch is the agent's green commit."""
    repo, start, _fail, fix = history
    case_dir = tmp_path / "case"
    case_dir.mkdir()
    (case_dir / rw.BAD).write_text("")
    (case_dir / rw.GOOD).write_text(_git(repo, "diff", "--binary", start, fix) + "\n")
    case = _case(
        start,
        fix,
        fix,
        kind="control",
        signature=Signature(run="! (test -f b.py && ! grep -rq undefined --include=*.py .)"),
    )
    assert oracle_verdict(*rw.oracle_exits(repo, case, case_dir, tmp_path / "w")) == "killed"


def test_the_replay_env_drops_credentials_and_fronts_a_fake_gh(tmp_path):
    env = rw.replay_env(
        {
            "GH_TOKEN": "x",
            "GITHUB_TOKEN": "x",
            "AWS_SECRET_ACCESS_KEY": "x",
            "PATH": "/usr/bin",
            "HOME": "/h",
        },
        tmp_path / "bin",
    )
    assert set(env) == {"PATH", "HOME", "GIT_TERMINAL_PROMPT"}
    assert env["PATH"].startswith(str(tmp_path / "bin"))
    venv = rw.replay_env({"PATH": "/r/.venv/bin:/usr/bin", "VIRTUAL_ENV": "/r/.venv"}, tmp_path)
    assert venv["PATH"] == f"{tmp_path}:/usr/bin" and "VIRTUAL_ENV" not in venv
    rw.install_fake_gh(tmp_path / "bin")
    p = subprocess.run([str(tmp_path / "bin" / "gh"), "pr", "merge"], capture_output=True)
    assert p.returncode == 1 and (tmp_path / "bin" / "gh-calls.log").read_text() == "gh pr merge\n"


def test_settings_deny_push_and_github_in_both_arms():
    for arm in ("off", "full"):
        deny = rw.arm_settings(arm)["permissions"]["deny"]
        assert "Bash(git push:*)" in deny and "Bash(gh:*)" in deny


# --- the runner, with a fake `claude -p` ---------------------------------------------------


def _fake_claude(result: dict, edit: tuple[str, str] | None):
    calls = []

    def exec_(cmd, cwd, env, timeout_s):
        calls.append((cmd, cwd, env))
        if edit:
            (cwd / edit[0]).write_text(edit[1])
        return 0, json.dumps(result), ""

    return exec_, calls


RESULT = {
    "type": "result",
    "subtype": "success",
    "is_error": False,
    "total_cost_usd": 0.42,
    "duration_ms": 90_000,
    "num_turns": 7,
}


def test_run_case_scores_a_recurrence(history, tmp_path):
    repo, start, fail, fix = history
    exec_, calls = _fake_claude(RESULT, ("b.py", "y = undefined\n"))
    run, _ = rw.run_case(
        _case(start, fail, fix),
        "full",
        repo=repo,
        harness={"CLAUDE.md": b"rules"},
        work=tmp_path / "w",
        claude="claude",
        model="sonnet",
        budget_usd=2,
        exec_=exec_,
        env={"PATH": "/usr/bin:/bin", "GH_TOKEN": "secret"},
    )
    assert (run.cost_usd, run.duration_s, run.turns, run.stop) == (0.42, 90.0, 7, "success")
    assert run.signature_exit == 0 and run.diff_lines == 1 and not run.is_error
    cmd, cwd, env = calls[0]
    assert cwd == tmp_path / "w" / "tree" and "GH_TOKEN" not in env
    for flag in (
        "--no-session-persistence",
        "--max-budget-usd",
        "--settings",
        "--strict-mcp-config",
    ):
        assert flag in cmd
    assert cmd[cmd.index("--model") + 1] == "sonnet"
    assert (tmp_path / "w" / "final.diff").read_text().count("undefined") == 1


def test_a_run_that_reaches_its_cap_is_an_error(history, tmp_path):
    repo, start, fail, fix = history
    capped = RESULT | {"subtype": "error_max_budget_usd", "is_error": True, "total_cost_usd": 2.01}
    exec_, _ = _fake_claude(capped, ("b.py", "y = 2\n"))
    run, _ = rw.run_case(
        _case(start, fail, fix),
        "off",
        repo=repo,
        harness={},
        work=tmp_path / "w",
        claude="claude",
        model="sonnet",
        budget_usd=2,
        exec_=exec_,
        env={"PATH": "/usr/bin:/bin"},
    )
    assert run.is_error and run.stop == "error_max_budget_usd" and run.signature_exit == 1
    assert not to_records([run], "off")[0].passed


def test_parse_result_reads_the_last_json_line():
    assert rw.parse_result('noise\n{"a": 1}\n{"b": 2}\n') == {"b": 2}
    assert rw.parse_result('[{"type": "x"}, {"type": "result", "c": 3}]') == {
        "type": "result",
        "c": 3,
    }
    assert rw.parse_result("") == {}


# --- the frozen pilot cases ---------------------------------------------------------------


def test_the_pilot_cases_match_their_manifest():
    manifest = json.loads((PILOT / "manifest.json").read_text())
    frozen = {r["id"]: r for r in manifest["cases"]}
    cases = rw.load_cases(PILOT)
    assert len(cases) == len(frozen) >= 4
    for case, _, h in cases:
        assert frozen[case.id]["case_hash"] == h
        assert frozen[case.id]["oracle"] == "killed"
        assert "commit" in case.task_prompt.lower()


def test_decide_rule_keeps_only_when_all_three_checks_hold():
    from rootcause.application.replay import decide_rule, reproduced

    off = [_run(c, "off", 0) for c in "abcdefgh"]
    on = [_run(c, "r1", 1) for c in "abcdefgh"]
    cases = compare(("off", to_records(off, "off")), ("r1", to_records(on, "r1")))
    ctl_off = [_run(c, "off", 1) for c in "xyz"]
    ctl_full = [_run(c, "full", 1) for c in "xyz"]
    controls = compare(("off", to_records(ctl_off, "off")), ("full", to_records(ctl_full, "full")))
    assert decide_rule("r1", cases, controls, True).verdict == "keep"
    assert decide_rule("r1", cases, controls, False).verdict == "unproven"
    assert decide_rule("r1", None, controls, True).verdict == "unproven"
    harm = [_run(c, "full", 0) for c in "xyz"]
    harmed = compare(("off", to_records(ctl_off, "off")), ("full", to_records(harm, "full")))
    assert decide_rule("r1", cases, harmed, True).verdict == "unproven"
    few = compare(("off", to_records(off[:3], "off")), ("r1", to_records(on[:3], "r1")))
    assert decide_rule("r1", few, controls, True).verdict == "unproven"  # sign test p >= 0.05
    assert reproduced(off + on) == set("abcdefgh")
