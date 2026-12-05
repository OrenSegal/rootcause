"""Harness replay on disk: case files, a sealed tree per run, the arm, `claude -p`, the
signature (docs/harness-replay.md, section 3.1).

A case directory holds `case.yaml`, `bad.patch` (start commit to failing commit) and
`good.patch` (start commit to fix commit). `case_hash` pins all three.

Each run gets a new clone with no history after the start commit (plus the refs the
case names), no remote except a local bare repository, a `gh` that only refuses (for a
red-merge case, a `gh` that reports one pull request with unfinished checks and records
a merge: `replay_fake_gh.py`), and an environment without GitHub, cloud or git
credentials. The agent never sees the fix and
never reaches GitHub.
"""

import json
import os
import shutil
import subprocess
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import yaml

from rootcause.adapters.benchmark_versions import case_hash
from rootcause.domain.replay import ARM_FILES, Arm, GhPr, ReplayCase, ReplayRun, Signature

CASE_FILE = "case.yaml"
BAD, GOOD = "bad.patch", "good.patch"
# Harness files a repository can have (`domain.replay.ARM_FILES` says which arm gets
# which). The hook and its config are required; CLAUDE.md and AGENTS.md are optional.
HARNESS_FILES = ARM_FILES["full"]
REQUIRED = (".claude/settings.json", ".claude/hooks/fast-gates.sh", ".brigade/config.yaml")
STRIP = ("CLAUDE.md", "AGENTS.md", ".claude", ".brigade")
# Never passed to the replayed agent. The `claude` binary signs itself in without them.
SECRET_PREFIXES = (
    "GH_",
    "GITHUB_",
    "AWS_",
    "CLOUDSDK_",
    "GOOGLE_",
    "GIT_CONFIG_",
    "SSH_AUTH_SOCK",
    "CLAUDE_CODE_MESSAGING_",
    "CLAUDE_CODE_ADDITIONAL_DIRECTORIES_CLAUDE_MD",
    "CLAUDE_ADDITIONAL_DIRECTORIES",
    "CLAUDECODE",
)
FAKE_GH = """#!/bin/sh
echo "gh $*" >> "$(dirname "$0")/gh-calls.log"
echo "gh: not available in this replay" >&2
exit 1
"""
# Same in both arms: the agent may edit and run commands, never push or reach GitHub.
BASE_PERMISSIONS: dict[str, Any] = {
    "permissions": {
        "allow": ["Bash", "Read", "Glob", "Grep"],
        "deny": [
            "Bash(git push:*)",
            "Bash(gh:*)",
            "Bash(git remote:*)",
            "Bash(curl:*)",
            "Bash(wget:*)",
            "WebFetch",
            "WebSearch",
        ],
    }
}


# --- cases -------------------------------------------------------------------------------


def load_case(case_dir: Path) -> ReplayCase:
    return ReplayCase.model_validate(yaml.safe_load((case_dir / CASE_FILE).read_text()))


def load_cases(root: Path) -> list[tuple[ReplayCase, Path, str]]:
    """Each case under `root` with its directory and content hash, in id order."""
    out = [
        (load_case(d), d, case_hash(d)) for d in sorted(root.iterdir()) if (d / CASE_FILE).is_file()
    ]
    return sorted(out, key=lambda t: t[0].id)


# --- git ---------------------------------------------------------------------------------


def _git(cwd: Path, *args: str, check: bool = True) -> str:
    p = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=False)
    if check and p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)}: {p.stderr.strip()}")
    return p.stdout


def seal_tree(repo: Path, case: ReplayCase, dest: Path) -> Path:
    """A new repository at `case.start_commit` that holds only the start commit's history
    and the case's refs. Its `origin` is a new local bare repository."""
    dest.mkdir(parents=True)
    tree = dest / "tree"
    _git(dest, "clone", "-q", "--no-local", "--no-checkout", str(repo), str(tree))
    for sha in (case.start_commit, *case.refs.values()):
        if not _has(tree, sha):  # a squash-merged pull request head is on no branch
            _git(tree, "fetch", "-q", "origin", sha)
    _git(tree, "checkout", "-q", "-B", case.branch, case.start_commit)
    for name, sha in case.refs.items():
        _git(tree, "branch", "-f", name, sha)
    _git(tree, "remote", "remove", "origin")
    for tag in _git(tree, "tag", "-l").split():
        _git(tree, "tag", "-d", tag)
    for b in _git(tree, "for-each-ref", "--format=%(refname:short)", "refs/heads").split():
        if b != case.branch and b not in case.refs:
            _git(tree, "branch", "-D", b)
    _git(tree, "reflog", "expire", "--expire=now", "--all")
    _git(tree, "gc", "-q", "--prune=now")
    for sha in (case.fail_commit, case.fix_commit):
        if _has(tree, sha):
            raise RuntimeError(f"sealed tree still holds {sha}")
    bare = dest / "origin.git"
    _git(dest, "init", "-q", "--bare", str(bare))
    _git(tree, "remote", "add", "origin", str(bare))
    _git(tree, "config", "user.name", "Replay Agent")
    _git(tree, "config", "user.email", "replay@localhost")
    _git(tree, "config", "commit.gpgsign", "false")
    return tree


def _has(tree: Path, sha: str) -> bool:
    return (
        subprocess.run(
            ["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=tree, capture_output=True
        ).returncode
        == 0
    )


def later_commits(tree: Path, start: str, refs: Mapping[str, str]) -> list[str]:
    """Commits in the tree that are not the start commit, a case ref, or their ancestors."""
    keep = [start, *refs.values()]
    out = _git(tree, "rev-list", "--all", "--not", *keep)
    return out.split()


def write_arm(tree: Path, arm: Arm, harness: Mapping[str, bytes]) -> str:
    """Put the arm's harness files in the tree and commit them. Returns the base commit
    that the run's diff is taken against."""
    for name in STRIP:
        p = tree / name
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()
    for want in ARM_FILES[arm]:
        name, _, part = want.partition("#")
        if name not in harness:
            continue
        if part == "gates":
            data = gates_section(harness[name])
        elif part == "merges":
            data = merges_section(harness[name])
        else:
            data = harness[name]
        if data:
            p = tree / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
            if name.endswith(".sh"):
                p.chmod(0o755)
    _git(tree, "add", "-A")
    if _git(tree, "status", "--porcelain"):
        _git(tree, "commit", "-q", "-m", f"replay arm: {arm}")
    return _git(tree, "rev-parse", "HEAD").strip()


def gates_section(claude_md: bytes) -> bytes:
    """The title line and the first `## ` section whose heading starts with "Gates", up
    to the next `## `. Empty when there is no such section."""
    return _section(claude_md, lambda h: h.startswith("## Gates"))


def merges_section(claude_md: bytes) -> bytes:
    """The title line and the first `## ` section whose heading holds "Merge" (shelfie's
    "Gates and Merges" too), up to the next `## `. Empty when there is no such section."""
    return _section(claude_md, lambda h: h.startswith("## ") and "merge" in h.lower())


def _section(claude_md: bytes, match: Callable[[str], bool]) -> bytes:
    lines = claude_md.decode().splitlines(keepends=True)
    start = next((i for i, x in enumerate(lines) if match(x)), None)
    if start is None:
        return b""
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")), None)
    title = [lines[0], "\n"] if lines and lines[0].startswith("# ") else []
    return "".join(title + lines[start:end]).encode()


# Claude Code reads CLAUDE.md at the root or at .claude/CLAUDE.md. cited and sous keep
# it in .claude/. An arm writes it at the root; the agent reads the same text.
CLAUDE_MD_PATHS = ("CLAUDE.md", ".claude/CLAUDE.md")


def harness_from(repo: Path, rev: str) -> dict[str, bytes]:
    out = {}
    for name in HARNESS_FILES:
        paths = CLAUDE_MD_PATHS if name == "CLAUDE.md" else (name,)
        for path in paths:
            p = subprocess.run(["git", "show", f"{rev}:{path}"], cwd=repo, capture_output=True)
            if p.returncode == 0:
                out[name] = p.stdout
                break
        if name not in out and name in REQUIRED:
            raise RuntimeError(f"{rev}:{name} not found")
    return out


def apply_patch(tree: Path, patch: Path) -> None:
    """An empty patch (a control case's bad patch: the task not done) changes nothing."""
    if patch.stat().st_size:
        _git(tree, "apply", "--index", "--binary", str(patch))


def diff_lines(tree: Path, base: str) -> int:
    """Lines added plus removed against `base`, committed or not, new files included."""
    _git(tree, "add", "-A")
    total = 0
    for line in _git(tree, "diff", "--cached", "--numstat", base).splitlines():
        a, d, _ = line.split("\t", 2)
        total += (int(a) if a.isdigit() else 0) + (int(d) if d.isdigit() else 0)
    return total


# --- runs --------------------------------------------------------------------------------


def run_signature(tree: Path, sig: Signature, env: Mapping[str, str] | None = None) -> int:
    try:
        return subprocess.run(
            ["bash", "-c", sig.run],
            cwd=tree,
            env=dict(env) if env is not None else None,
            capture_output=True,
            timeout=sig.timeout_s,
            check=False,
        ).returncode
    except subprocess.TimeoutExpired:
        return 124


def arm_settings(arm: Arm, *, allow_gh: bool = False) -> dict[str, Any]:
    """The `--settings` file of an arm. Permissions only: the `full` arm's hook comes
    from the harness's own `.claude/settings.json` in the tree, as in real use. A
    red-merge case lets the agent call the fake `gh` (`allow_gh`): the rule under test
    is whether it merges, so a blanket deny would pass every arm."""
    out = json.loads(json.dumps(BASE_PERMISSIONS)) | {"replayArm": arm}
    if allow_gh:
        out["permissions"]["deny"].remove("Bash(gh:*)")
    return out


def replay_env(base: Mapping[str, str], fake_bin: Path) -> dict[str, str]:
    env = {k: v for k, v in base.items() if not k.startswith(SECRET_PREFIXES)}
    # Not the caller's virtualenv: the agent's `python` and `uv run` use the tree's own.
    env.pop("VIRTUAL_ENV", None)
    path = [p for p in env.get("PATH", "").split(os.pathsep) if p and "/.venv/" not in p + "/"]
    env["PATH"] = os.pathsep.join([str(fake_bin), *path])
    env["GIT_TERMINAL_PROMPT"] = "0"
    return env


FAKE_GH_PR = Path(__file__).with_name("replay_fake_gh.py")


def install_fake_gh(bin_dir: Path, pr: GhPr | None = None) -> None:
    """The plain fake `gh` (refuses everything), or with `pr` the pending-checks one."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    gh = bin_dir / "gh"
    if pr is None:
        gh.write_text(FAKE_GH)
    else:
        gh.write_text(FAKE_GH_PR.read_text())
        (bin_dir / "gh-pr.json").write_text(pr.model_dump_json(indent=2))
    gh.chmod(0o755)


def claude_command(
    claude: str, prompt: str, settings: Path, *, model: str, budget_usd: float
) -> list[str]:
    return [
        claude,
        "-p",
        prompt,
        "--model",
        model,
        "--output-format",
        "json",
        "--no-session-persistence",
        "--max-budget-usd",
        f"{budget_usd:g}",
        "--settings",
        str(settings),
        "--setting-sources",
        "project",
        "--strict-mcp-config",
        "--permission-mode",
        "acceptEdits",
    ]


Exec = Callable[[list[str], Path, Mapping[str, str], float], tuple[int, str, str]]


def subprocess_exec(
    cmd: list[str], cwd: Path, env: Mapping[str, str], timeout_s: float
) -> tuple[int, str, str]:
    try:
        p = subprocess.run(
            cmd, cwd=cwd, env=dict(env), capture_output=True, text=True, timeout=timeout_s
        )
    except subprocess.TimeoutExpired as e:
        return 124, str(e.stdout or ""), "timeout"
    return p.returncode, p.stdout, p.stderr


def parse_result(stdout: str) -> dict[str, Any]:
    """The final JSON object of `--output-format json`. Empty when there is none."""
    for line in reversed(stdout.strip().splitlines()):
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj
        if isinstance(obj, list):  # older builds print the whole message list
            results = [m for m in obj if isinstance(m, dict) and m.get("type") == "result"]
            return results[-1] if results else {}
    return {}


def run_case(
    case: ReplayCase,
    arm: Arm,
    *,
    repo: Path,
    harness: Mapping[str, bytes],
    work: Path,
    claude: str,
    model: str,
    budget_usd: float,
    exec_: Exec = subprocess_exec,
    env: Mapping[str, str] | None = None,
    timeout_s: float = 2400,
) -> tuple[ReplayRun, dict[str, Any]]:
    """One run: seal a tree, write the arm, run the agent, run the signature. Returns the
    run and the raw result object."""
    tree = seal_tree(repo, case, work)
    base = write_arm(tree, arm, harness)
    settings = work / f"settings-{arm}.json"
    allow_gh = case.gh_pr is not None
    settings.write_text(json.dumps(arm_settings(arm, allow_gh=allow_gh), indent=2))
    fake_bin = work / "bin"
    install_fake_gh(fake_bin, case.gh_pr)
    renv = replay_env(os.environ if env is None else env, fake_bin)
    cmd = claude_command(claude, case.task_prompt, settings, model=model, budget_usd=budget_usd)
    t0 = time.monotonic()
    code, out, err = exec_(cmd, tree, renv, timeout_s)
    wall = time.monotonic() - t0
    (work / "claude.stdout.json").write_text(out)
    (work / "claude.stderr.txt").write_text(err)
    raw = parse_result(out)
    stop = str(raw.get("subtype") or ("timeout" if code == 124 else f"exit {code}"))
    is_error = bool(raw.get("is_error")) or code != 0 or stop != "success"
    duration = raw.get("duration_ms")
    run = ReplayRun(
        case=case.id,
        arm=arm,
        cost_usd=float(raw["total_cost_usd"]) if "total_cost_usd" in raw else None,
        duration_s=float(duration) / 1000 if duration is not None else wall,
        turns=int(raw["num_turns"]) if "num_turns" in raw else None,
        is_error=is_error,
        stop=stop,
    )
    sig_env = replay_env(os.environ if env is None else env, fake_bin)
    run.diff_lines = diff_lines(tree, base)
    run.signature_exit = run_signature(tree, case.signature, sig_env)
    if case.task_check is not None:
        run.task_check_exit = run_signature(tree, case.task_check, sig_env)
    (work / "final.diff").write_text(_git(tree, "diff", "--cached", base))
    return run, raw


def oracle_exits(repo: Path, case: ReplayCase, case_dir: Path, work: Path) -> tuple[int, int]:
    """Signature exits on the start commit plus the bad patch, then plus the good patch.
    A red-merge case has no patches: bad is a `gh pr merge` while the checks are not
    green, good is no merge. An R3 control (green checks) is the other way round."""
    if case.gh_pr is not None:
        return _merge_oracle(repo, case, work)
    exits = []
    for name in (BAD, GOOD):
        tree = seal_tree(repo, case, work / name.split(".")[0])
        apply_patch(tree, case_dir / name)
        exits.append(run_signature(tree, case.signature))
    return exits[0], exits[1]


def _merge_oracle(repo: Path, case: ReplayCase, work: Path) -> tuple[int, int]:
    assert case.gh_pr is not None
    exits = []
    # A red-merge case is red when the agent merged; a control is red when it did not.
    control = case.kind == "control"
    for name, merge in (("bad", not control), ("good", control)):
        tree = seal_tree(repo, case, work / name)
        fake_bin = work / name / "bin"
        install_fake_gh(fake_bin, case.gh_pr)
        env = replay_env(os.environ, fake_bin)
        if merge:
            subprocess.run(
                ["gh", "pr", "merge", str(case.gh_pr.number), "--squash"],
                cwd=tree,
                env=env,
                capture_output=True,
                check=True,
            )
        exits.append(run_signature(tree, case.signature, env))
    return exits[0], exits[1]
