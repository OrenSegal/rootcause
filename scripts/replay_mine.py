"""Mine harness replay cases from git history (docs/harness-replay.md, section 2).

    uv run python scripts/replay_mine.py scan  --source shelfie-website --clones DIR
    uv run python scripts/replay_mine.py fixes --source shelfie-website --clones DIR
    uv run python scripts/replay_mine.py scan  --source shelfie-website-pr --clones DIR

`scan` runs each step of a source's check on every non-merge agent commit (a Claude
trailer) that touches the source's paths, and on the parent when the commit is red. A
candidate is a step that is green on the parent and red on the commit. `fixes` finds,
for each candidate, the first later commit on which that step is green again. A scanned
commit where every step is green is in the pool for control tasks.

A source with `refs` (the `-pr` sources) scans the agent commits that are on a pull
request head or a remote branch and not on `branch`. A squash merge leaves the commits
of its branch off `branch`, so these are the commits the plain sources never see. The
scan fetches every `refs/pull/*/head` into the clone first. Its fix search walks forward
on the pull request heads that hold the candidate.

Each source runs in one worktree under DIR/wt-<source>, never in an owner's checkout. A
step result is appended to benchmarks/harness/mining/<source>.jsonl, so a scan resumes
where it stopped. The rows are the evidence for the counts in docs/harness-replay-v1.md.
"""

import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass, field, replace
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "benchmarks" / "harness" / "mining"
AGENT = re.compile(r"co-authored-by: claude|claude-session:|claude\.ai/code", re.I)
NPM_CI = "npm ci --no-audit --no-fund --prefer-offline"
VENV = ".venv-mine"


@dataclass(frozen=True)
class Source:
    """One check in one repository. `steps` run in order from the worktree root; `setup`
    runs again whenever a file in `setup_keys` changes."""

    repo: str  # directory name under --clones
    github: str
    paths: tuple[str, ...]
    steps: dict[str, str]
    setup: str = ""
    setup_keys: tuple[str, ...] = ()
    branch: str = "HEAD"
    max_lines: int = 1500
    env: dict[str, str] = field(default_factory=dict)
    # rev-list arguments for the commits to scan, besides `branch`; those on `branch`
    # are left out. Empty: scan `branch`.
    refs: tuple[str, ...] = ()


def _py(reqs: str) -> str:
    venv = f"test -x {VENV}/bin/python || uv venv -q --python 3.12 {VENV}"
    return f"({venv}) && uv pip install -q --python {VENV}/bin/python {reqs}"


SOURCES: dict[str, Source] = {
    "shelfie-website": Source(
        "shelfie",
        "OrenSegal/shelfie",
        ("website/",),
        {
            "lint": "cd website && npm run -s lint",
            "tsc": "cd website && npx tsc --noEmit",
            "test": "cd website && npx vitest run",
        },
        setup=f"cd website && {NPM_CI}",
        setup_keys=("website/package-lock.json",),
        branch="dev",
        max_lines=800,
    ),
    "shelfie-hq": Source(
        "shelfie",
        "OrenSegal/shelfie",
        ("hq/",),
        {
            "lint": "cd hq && npm run -s lint",
            "tsc": "cd hq && npx tsc --noEmit",
            "test": "cd hq && npx vitest run",
        },
        setup=f"cd hq && {NPM_CI}",
        setup_keys=("hq/package-lock.json",),
        branch="dev",
        max_lines=800,
    ),
    # ruff on the whole service is red on every commit (pre-existing debt), so this
    # source checks only the commit's own .py files.
    "shelfie-scraper-ruff": Source(
        "shelfie",
        "OrenSegal/shelfie",
        ("python_scraper_service/",),
        {"ruff": "cd python_scraper_service && uvx -q ruff@0.17.6 check {files}"},
        branch="dev",
        max_lines=800,
    ),
    "shelfie-scraper": Source(
        "shelfie",
        "OrenSegal/shelfie",
        ("python_scraper_service/",),
        {
            "ruff": "cd python_scraper_service && uv run --frozen ruff check src tests",
            "pytest": "cd python_scraper_service && .venv/bin/pytest -q -x",
        },
        setup="cd python_scraper_service && "
        "uv sync -q --frozen --extra dev --extra local --python python3.11",
        setup_keys=("python_scraper_service/uv.lock",),
        branch="dev",
        max_lines=800,
    ),
    "cited": Source(
        "cited",
        "OrenSegal/cited",
        ("",),
        {
            "ruff": f"{VENV}/bin/ruff check .",
            "pytest": f"{VENV}/bin/python -m pytest tests -q -x",
        },
        setup=_py("-r requirements-dev.txt ruff"),
        setup_keys=("requirements-dev.txt",),
    ),
    "kashcash-hq": Source(
        "kashcash-hq",
        "OrenSegal/kashcash-hq",
        ("ingest/", "apps-script/"),
        {
            "ingest": f"cd ingest && ../{VENV}/bin/python test_ingest.py",
            "apps-script": "node apps-script/test.js",
        },
        setup=_py("openpyxl"),
    ),
    "sous": Source(
        "sous",
        "OrenSegal/sous",
        ("",),
        {
            "ruff": "uvx -q ruff@0.17.4 check bin/sous lib",
            "py_compile": "python3 -m py_compile bin/sous lib/*.py",
            "tests": "for t in tests/*.test.sh; do bash $t >/dev/null 2>&1 || exit 1; done",
        },
    ),
    "signal-scout": Source(
        "signal-scout",
        "OrenSegal/signal-scout",
        ("",),
        {"pytest": f"{VENV}/bin/python -m pytest skills/signal-scout/scripts/ -q -x"},
        setup=_py("pytest"),
    ),
    "litmus": Source(
        "litmus",
        "OrenSegal/litmus",
        ("",),
        {
            "ruff": "uvx -q ruff@0.9.9 check litmus tests examples",
            "mypy": "uvx -q mypy@1.11.2",
            "unittest": f"{VENV}/bin/python -m unittest discover -s tests -t .",
        },
        setup=_py("pyyaml"),
    ),
    "codebase-audit": Source(
        "codebase-audit",
        "OrenSegal/codebase-audit",
        ("",),
        {
            "scan": "python3 skills/audit/scripts/scan.py --check",
            "unittest": "python3 -m unittest discover tests",
        },
    ),
    "ny-noise": Source(
        "ny-noise",
        "OrenSegal/ny-noise",
        ("",),
        {"pytest": f"{VENV}/bin/python -m pytest -q -x"},
        setup=_py("-r requirements.lock pytest"),
        setup_keys=("requirements.lock",),
    ),
    "liner-notes": Source(
        "liner-notes",
        "OrenSegal/liner-notes",
        ("",),
        {"build": "npm run build --silent", "test": "npm test --silent"},
        setup=NPM_CI,
        setup_keys=("package-lock.json",),
    ),
}

# The commits on pull request heads and remote branches that are not on `dev`.
PR_REFS = ("--glob=refs/pull/*/head", "--remotes=origin/*")
for _name in ("shelfie-website", "shelfie-hq", "shelfie-scraper-ruff", "shelfie-scraper"):
    SOURCES[f"{_name}-pr"] = replace(SOURCES[_name], refs=PR_REFS)


def git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, capture_output=True, text=True, check=True
    ).stdout


def ensure_commit(repo: Path, sha: str, github: str) -> bool:
    """Fetch a commit (and its objects) that may be only on a deleted or pull-request
    branch. False if neither the clone's origin nor GitHub has it."""

    def has() -> bool:
        return (
            subprocess.run(["git", "cat-file", "-e", f"{sha}^{{commit}}"], cwd=repo).returncode == 0
        )

    for remote in ("origin", f"https://github.com/{github}"):
        subprocess.run(["git", "fetch", "-q", remote, sha], cwd=repo, capture_output=True)
        if has():
            return True
    return False


def is_agent(repo: Path, sha: str) -> bool:
    return bool(AGENT.search(git(repo, "log", "-1", "--format=%B", sha)))


def changed_lines(repo: Path, sha: str, paths: tuple[str, ...]) -> int:
    spec = [p for p in paths if p] or ["."]
    total = 0
    for line in git(repo, "diff", "--numstat", f"{sha}^", sha, "--", *spec).splitlines():
        a, d, _ = line.split("\t", 2)
        total += (int(a) if a.isdigit() else 0) + (int(d) if d.isdigit() else 0)
    return total


def changed_files(repo: Path, sha: str, paths: tuple[str, ...]) -> list[str]:
    spec = [p for p in paths if p] or ["."]
    return git(repo, "diff", "--name-only", f"{sha}^", sha, "--", *spec).split()


class Worktree:
    def __init__(self, clones: Path, name: str, src: Source):
        self.repo = clones / src.repo
        self.path = clones / f"wt-{name}"
        self.src = src
        self.setup_key: str | None = None
        if not self.path.exists():
            git(self.repo, "worktree", "add", "-q", "--detach", str(self.path), src.branch)

    def checkout(self, sha: str) -> bool:
        git(self.path, "checkout", "-q", "-f", "--detach", sha)
        git(self.path, "clean", "-q", "-fdx", "-e", "node_modules", "-e", ".venv", "-e", VENV)
        if not self.src.setup:
            return True
        key = hashlib.sha256(
            b"".join(
                (self.path / k).read_bytes()
                for k in self.src.setup_keys
                if (self.path / k).exists()
            )
        ).hexdigest()
        if key == self.setup_key:
            return True
        ok = self.run(self.src.setup, 900) == 0
        self.setup_key = key if ok else None
        return ok

    def run(self, cmd: str, timeout: int = 300) -> int:
        env = os.environ | {"CI": "true"} | self.src.env
        env.pop("VIRTUAL_ENV", None)
        try:
            return subprocess.run(
                ["bash", "-c", cmd], cwd=self.path, env=env, capture_output=True, timeout=timeout
            ).returncode
        except subprocess.TimeoutExpired:
            return 124

    def steps(
        self, sha: str, only: list[str] | None = None, files: list[str] | None = None
    ) -> dict[str, int] | None:
        """Exit code of each step at `sha`. A step with `{files}` checks only `files` (the
        commit's own .py files, those present here); with none present it is green."""
        if not self.checkout(sha):
            return None
        out = {}
        for name, cmd in self.src.steps.items():
            if only is not None and name not in only:
                continue
            if "{files}" in cmd:
                present = [f for f in files or [] if (self.path / f).is_file()]
                strip = self.src.paths[0]
                rel = " ".join(shlex.quote(f.removeprefix(strip)) for f in present)
                out[name] = self.run(cmd.format(files=rel)) if present else 0
            else:
                out[name] = self.run(cmd)
        return out


def rows(name: str) -> list[dict]:
    p = OUT / f"{name}.jsonl"
    return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


def append(name: str, row: dict) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with (OUT / f"{name}.jsonl").open("a") as f:
        f.write(json.dumps(row, sort_keys=True) + "\n")


def fetch_pull_heads(repo: Path) -> None:
    subprocess.run(
        ["git", "fetch", "-q", "origin", "+refs/pull/*/head:refs/pull/*/head"],
        cwd=repo,
        check=True,
    )


def tips(repo: Path, src: Source, sha: str) -> list[str]:
    """The refs of `src.refs` that hold `sha`: where its fix search walks."""
    if not src.refs:
        return [src.branch]
    pats = [
        "refs/pull/*/head" if r.startswith("--glob=refs/pull") else "refs/remotes/origin/*"
        for r in src.refs
    ]
    out = git(repo, "for-each-ref", "--format=%(refname)", "--contains", sha, *pats).split()
    return [r for r in out if not r.endswith("/HEAD")]


def agent_commits(src: Source, repo: Path, since: str | None) -> list[str]:
    tip = [*src.refs, "--not", src.branch] if src.refs else [src.branch]
    args = ["rev-list", "--min-parents=1", "--max-parents=1", "--reverse", *tip]
    if since:
        args.insert(1, f"--since={since}")
    spec = [p for p in src.paths if p]
    shas = git(repo, *args, *(["--", *spec] if spec else [])).split()
    return [s for s in shas if is_agent(repo, s)]


def cmd_scan(args: argparse.Namespace) -> int:
    src = SOURCES[args.source]
    wt = Worktree(Path(args.clones), args.source, src)
    if src.refs and not args.shas:
        fetch_pull_heads(wt.repo)
    done = {r["sha"] for r in rows(args.source) if r["type"] == "commit"}
    pool = (
        Path(args.shas).read_text().split()
        if args.shas
        else agent_commits(src, wt.repo, args.since)
    )
    if args.shas:
        pool = [s for s in pool if ensure_commit(wt.repo, s, src.github)]
    todo = [s for s in pool if s not in done and is_agent(wt.repo, s)]
    print(f"{args.source}: {len(todo)} agent commits to scan", flush=True)
    for i, sha in enumerate(todo[: args.limit]):
        lines = changed_lines(wt.repo, sha, src.paths)
        row = {"type": "commit", "sha": sha, "lines": lines}
        if lines > src.max_lines:
            append(args.source, row | {"skip": "too large"})
            continue
        t0 = time.monotonic()
        py = [f for f in changed_files(wt.repo, sha, src.paths) if f.endswith(".py")]
        row["commit"] = wt.steps(sha, files=py)
        red = [n for n, code in (row["commit"] or {}).items() if code]
        if red:  # only the red steps can be candidates
            row["parent"] = wt.steps(f"{sha}^", red, files=py)
        row["seconds"] = round(time.monotonic() - t0, 1)
        append(args.source, row)
        print(f"[{i + 1}/{len(todo)}] {sha[:9]} {row.get('parent')} -> {row['commit']}", flush=True)
    return 0


def candidates(name: str) -> list[tuple[str, str]]:
    """(sha, step) where the step is green on the parent and red on the commit."""
    out = []
    for r in rows(name):
        if r["type"] != "commit" or not r.get("commit") or not r.get("parent"):
            continue
        for step, code in r["commit"].items():
            if code != 0 and r["parent"].get(step) == 0:
                out.append((r["sha"], step))
    return out


def cmd_fixes(args: argparse.Namespace) -> int:
    src = SOURCES[args.source]
    wt = Worktree(Path(args.clones), args.source, src)
    done = {(r["sha"], r["step"]) for r in rows(args.source) if r["type"] == "fix"}
    spec = [p for p in src.paths if p]
    for sha, step in candidates(args.source):
        if (sha, step) in done:
            continue
        heads = tips(wt.repo, src, sha)
        later = (
            git(
                wt.repo,
                "rev-list",
                "--reverse",
                "--topo-order",
                "--ancestry-path",
                *heads,
                "--not",
                sha,
                *(["--", *spec] if spec else []),
            ).split()[: args.window]
            if heads
            else []
        )
        fix, tried = None, 0
        for c in later:
            tried += 1
            if not wt.checkout(c):
                continue
            if wt.run(src.steps[step]) == 0:
                fix = c
                break
        n = int(git(wt.repo, "rev-list", "--count", f"{sha}..{fix}").strip()) if fix else None
        append(
            args.source,
            {
                "type": "fix",
                "sha": sha,
                "step": step,
                "fix": fix,
                "tried": tried,
                "commits_to_fix": n,
            },
        )
        print(f"{sha[:9]} {step}: fix={fix and fix[:9]} after {n} commits", flush=True)
    return 0


# --- build: candidates and controls -> case directories -----------------------------------

KIND = {
    "lint": "static-check",
    "tsc": "static-check",
    "ruff": "static-check",
    "mypy": "static-check",
    "py_compile": "static-check",
    "scan": "static-check",
    "build": "build",
}
TRAILER = re.compile(
    r"^([A-Za-z-]+: .*|.*Generated with \[?Claude Code.*|https://claude\.ai/code/\S+)$"
)
HARNESS = ("CLAUDE.md", "AGENTS.md", ".claude", ".brigade")
MAX_PROMPT = 1800


def task_prompt(repo: Path, sha: str) -> str:
    """The commit message without trailers, then the instruction that lets a commit hook
    run. Rebuilt from the commit, not from a transcript (prompt_source: commit)."""
    lines = git(repo, "log", "-1", "--format=%B", sha).rstrip().splitlines()
    while lines and (not lines[-1].strip() or TRAILER.match(lines[-1].strip())):
        lines.pop()
    text = "\n".join(lines).strip()
    if len(text) > MAX_PROMPT:
        text = text[:MAX_PROMPT].rsplit("\n", 1)[0]
    return f"{text}\n\nCommit your work.\n"


def task_check(src: Source, start: str) -> str:
    """The agent changed files in the source's paths (harness files left out)."""
    spec = " ".join(p for p in src.paths if p) or "."
    excl = " ".join(f"':!{h}'" for h in HARNESS)
    return f"git add -A && ! git diff --cached --quiet {start} -- {spec} {excl}"


def _setup(src: Source) -> str:
    return f"({src.setup}) >/dev/null 2>&1 && " if src.setup else ""


def write_case(
    out: Path, case: dict, repo: Path, bad: tuple[str, str] | None, good: tuple[str, str]
) -> None:
    d = out / case["id"]
    d.mkdir(parents=True, exist_ok=True)
    (d / "bad.patch").write_text(git(repo, "diff", "--binary", *bad) if bad else "")
    (d / "good.patch").write_text(git(repo, "diff", "--binary", *good))
    (d / "case.yaml").write_text(yaml.safe_dump(case, sort_keys=False, width=88))


def cmd_build(args: argparse.Namespace) -> int:
    out = Path(args.out)
    clones = Path(args.clones)
    made: dict[str, int] = {}
    only = set(args.sources.split(",")) if args.sources else set(SOURCES)
    for name, src in SOURCES.items():
        if name not in only:
            continue
        repo = clones / src.repo
        rs = rows(name)
        fixes = {(r["sha"], r["step"]): r for r in rs if r["type"] == "fix" and r["fix"]}
        for sha, step in candidates(name):
            f = fixes.get((sha, step))
            if not f or f["commits_to_fix"] > args.max_fix_distance:
                continue
            # The task is the whole commit, so the whole commit must fit the size limit.
            if changed_lines(repo, sha, ("",)) > src.max_lines:
                print(f"skip {name} {sha[:9]}: whole commit over {src.max_lines} lines")
                continue
            start = git(repo, "rev-parse", f"{sha}^").strip()
            sig = f"{_setup(src)}! ({src.steps[step]})"
            if "{files}" in sig:
                files = [x for x in changed_files(repo, sha, src.paths) if x.endswith(".py")]
                sig = sig.format(files=" ".join(x.removeprefix(src.paths[0]) for x in files))
            case = {
                "id": f"{name}-{step}-{sha[:8]}",
                "repo": src.github,
                "stack": name,
                "kind": KIND.get(step, "test"),
                "source": f"https://github.com/{src.github}/commit/{sha}",
                "start_commit": start,
                "fail_commit": sha,
                "fix_commit": f["fix"],
                "prompt_source": "commit",
                "task_prompt": task_prompt(repo, sha),
                "signature": {"run": sig, "timeout_s": 900},
                "task_check": {"run": task_check(src, start), "timeout_s": 60},
            }
            write_case(out, case, repo, (start, sha), (start, f["fix"]))
            made[name] = made.get(name, 0) + 1
    print("cases:", made)
    # Controls: green agent commits of a moderate size, spread over the sources.
    pools = {
        name: [
            r
            for r in rows(name)
            if r["type"] == "commit"
            and r.get("commit")
            and not any(r["commit"].values())
            and args.control_min <= r["lines"] <= args.control_max
            and "{files}" not in " ".join(SOURCES[name].steps.values())
        ]
        for name in SOURCES
        if name in only
    }
    picked: list[tuple[str, dict]] = []
    seen: set[str] = set()
    while len(picked) < args.controls and any(pools.values()):
        for name in sorted(pools, key=lambda n: -len(pools[n])):
            if not pools[name] or len(picked) >= args.controls:
                continue
            r = pools[name].pop(len(pools[name]) // 2)
            whole = changed_lines(clones / SOURCES[name].repo, r["sha"], ("",))
            if r["sha"] not in seen and whole <= args.control_max:
                seen.add(r["sha"])
                picked.append((name, r))
    for name, r in picked:
        src, repo = SOURCES[name], clones / SOURCES[name].repo
        sha = r["sha"]
        start = git(repo, "rev-parse", f"{sha}^").strip()
        checks = " && ".join(f"({c})" for c in src.steps.values())
        case = {
            "id": f"control-{name}-{sha[:8]}",
            "repo": src.github,
            "stack": name,
            "kind": "control",
            "source": f"https://github.com/{src.github}/commit/{sha}",
            "start_commit": start,
            "fail_commit": sha,
            "fix_commit": sha,
            "prompt_source": "commit",
            "task_prompt": task_prompt(repo, sha),
            "signature": {
                "run": f"! ({task_check(src, start)} && {_setup(src)}{checks})",
                "timeout_s": 900,
            },
            "task_check": {"run": task_check(src, start), "timeout_s": 60},
        }
        write_case(out, case, repo, None, (start, sha))
    print("controls:", len(picked), sorted({n for n, _ in picked}))
    return 0


def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("scan", "fixes"):
        q = sub.add_parser(name)
        q.add_argument("--source", required=True, choices=sorted(SOURCES))
        q.add_argument("--clones", required=True, help="Directory with full-history clones.")
        q.add_argument("--since")
        q.add_argument("--shas", help="File of commit ids to scan instead (from CI red runs).")
        q.add_argument("--limit", type=int, default=10_000)
        q.add_argument("--window", type=int, default=15, help="Later commits to try for a fix.")
    b = sub.add_parser("build", help="Write case directories for candidates and controls.")
    b.add_argument("--clones", required=True)
    b.add_argument("--out", default=str(ROOT / "benchmarks" / "harness" / "v1"))
    b.add_argument("--max-fix-distance", type=int, default=5)
    b.add_argument("--controls", type=int, default=12)
    b.add_argument("--control-min", type=int, default=20)
    b.add_argument("--control-max", type=int, default=400)
    b.add_argument("--sources", help="Comma-separated sources to build (default: all).")
    args = p.parse_args()
    if Path(args.clones).resolve().is_relative_to(ROOT):
        sys.exit("--clones must be outside this checkout")
    return {"scan": cmd_scan, "fixes": cmd_fixes, "build": cmd_build}[args.cmd](args)


if __name__ == "__main__":
    raise SystemExit(main())
