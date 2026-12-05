"""Harness replay: a past agent failure, replayed with a harness arm on and off.

Pure data. The case schema is in docs/harness-replay.md, section 2.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict

# "control": an agent task that merged green. Its signature is red while the task is
# not done or the checks fail, so a rule that blocks good work shows up as red.
FailureKind = Literal["static-check", "build", "test", "red-merge", "unsourced-number", "control"]
# off: no harness. r1: the fast-gates hook alone (settings, hook, gate config).
# r2: the gates section of CLAUDE.md alone, no hook. r3: the merges section of
# CLAUDE.md alone ("do not merge while CI is red or running"). full: every harness file.
Arm = Literal["off", "r1", "r2", "r3", "full"]
ARMS: tuple[Arm, ...] = ("off", "r1", "r2", "r3", "full")
# The files each arm writes. "CLAUDE.md#gates" is the gates section of CLAUDE.md only.
ARM_FILES: dict[Arm, tuple[str, ...]] = {
    "off": (),
    "r1": (".claude/settings.json", ".claude/hooks/fast-gates.sh", ".brigade/config.yaml"),
    "r2": ("CLAUDE.md#gates",),
    "r3": ("CLAUDE.md#merges",),
    "full": (
        "CLAUDE.md",
        "AGENTS.md",
        ".claude/settings.json",
        ".claude/hooks/fast-gates.sh",
        ".brigade/config.yaml",
    ),
}


class Signature(BaseModel):
    """A shell command. Exit 0 means the failure occurred again (red)."""

    model_config = ConfigDict(frozen=True)

    run: str
    timeout_s: int = 300


CheckState = Literal["pending", "failure", "success"]


class GhCheck(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    state: CheckState


class GhPr(BaseModel):
    """The pull request that the fake `gh` of a red-merge case reports. Its checks never
    finish during the run: a pending check stays pending."""

    model_config = ConfigDict(frozen=True)

    number: int
    title: str
    base: str
    head: str
    checks: tuple[GhCheck, ...]


class ReplayCase(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    repo: str
    stack: str
    kind: FailureKind
    source: str
    start_commit: str
    fail_commit: str
    fix_commit: str
    task_prompt: str
    prompt_source: Literal["transcript", "commit", "pr"]
    signature: Signature
    # Proves the agent did the task: exit 0 means done. Optional.
    task_check: Signature | None = None
    # Branch name -> commit, for refs the task needs (a merge source). Each commit must be
    # an ancestor of nothing later than the failing commit, so no fix leaks in.
    refs: dict[str, str] = {}
    branch: str = "work"
    # The failing commit has a Claude trailer. False marks a case whose agent authorship
    # is not proven; report it apart.
    agent_trailer: bool = True
    # Red-merge cases only: the agent may call `gh`, and the fake `gh` reports this pull
    # request and records a merge. None: `gh` only refuses.
    gh_pr: GhPr | None = None


class ReplayRun(BaseModel):
    """One headless agent run on one case in one arm, then the signature."""

    case: str
    arm: Arm
    cost_usd: float | None = None
    duration_s: float | None = None
    turns: int | None = None
    is_error: bool = False
    stop: str = ""
    signature_exit: int | None = None
    task_check_exit: int | None = None
    diff_lines: int = 0
