"""The flywheel: production misses become reviewed benchmark cases, the benchmark grows in
frozen versions, and a retrained adapter ships only through a gate fixed in advance.

Everything here is pure: it reads ledger rows, manifests and diff reports, and returns
decisions. Reading and writing files is in adapters/benchmark_versions.py and
composition.py. docs/flywheel.md says which steps are automatic and which need a person.
"""

import hashlib
from collections.abc import Iterable, Mapping, Sequence
from typing import Literal

from pydantic import BaseModel

from rootcause.application.diff import DiffReport
from rootcause.application.monitor import (
    LiveLabel,
    LiveReview,
    LiveVerdict,
    Scored,
    join,
    key,
    sampled,
)
from rootcause.domain.scenario import TruthClass

# --- 1. The review queue ----------------------------------------------------------------

QueueReason = Literal["labelled wrong", "disagrees with rules", "random correct sample"]
RULES = "rules"
# The share of correct, labelled verdicts that go in the queue, so a reviewer also sees
# cases the label calls right. A label rule that is wrong in a way the verdict shares is
# only found there.
CORRECT_SAMPLE = 0.10


class QueueItem(BaseModel):
    repo: str
    run_id: int
    run_url: str
    provider: str
    reasons: list[QueueReason]
    verdict_class: TruthClass | None
    verdict_commit: str | None
    verdict_rule: str | None
    rules_class: TruthClass | None
    label_class: TruthClass | None  # None: no label yet, or the label rules dropped it
    label_commit: str | None
    label_reason: str  # the label rule's reason, "pending" when there is no label row


def _same_answer(
    cls_a: TruthClass | None, commit_a: str | None, cls_b: TruthClass | None, commit_b: str | None
) -> bool:
    if cls_a != cls_b:
        return False
    if cls_a != "change":
        return True
    a, b = commit_a or "", commit_b or ""
    n = min(len(a), len(b))
    return n >= 7 and a[:n] == b[:n]


def rules_answer(
    s: Scored, rules_rows: Mapping[tuple[str, int], LiveVerdict]
) -> tuple[TruthClass | None, str | None]:
    """What the rules provider said about this run: its own ledger row when there is one,
    else what the monitor recorded beside the model's verdict. (None, None) for a rules
    abstention or when nothing was recorded."""
    own = rules_rows.get(key(s.verdict))
    if own is not None:
        return own.truth_class, own.commit
    return s.verdict.rules_class, s.verdict.rules_commit


def queue(
    verdicts: Iterable[LiveVerdict],
    labels: Iterable[LiveLabel],
    reviews: Iterable[LiveReview] = (),
    *,
    correct_rate: float = CORRECT_SAMPLE,
    rules_provider: str = RULES,
) -> list[QueueItem]:
    """The verdicts a person should review: each one the label calls wrong, each model
    verdict that disagrees with the rules provider, and a deterministic `correct_rate`
    sample of the ones the label calls right. A run already reviewed is not queued again.
    The sample hashes the run id with its own salt, so it does not follow the monitor's
    triage sample."""
    rows = join(verdicts, labels)
    done = {key(r) for r in reviews}
    rules_rows = {key(s.verdict): s.verdict for s in rows if s.verdict.provider == rules_provider}
    out: list[QueueItem] = []
    for s in rows:
        v = s.verdict
        if key(v) in done:
            continue
        reasons: list[QueueReason] = []
        if s.correct is False:
            reasons.append("labelled wrong")
        r_cls, r_commit = (None, None)
        if v.provider != rules_provider:
            r_cls, r_commit = rules_answer(s, rules_rows)
            answered = v.truth_class is not None and r_cls is not None
            if answered and not _same_answer(v.truth_class, v.commit, r_cls, r_commit):
                reasons.append("disagrees with rules")
        if (
            not reasons
            and s.correct is True
            and sampled(f"review:{v.repo}", v.run_id, correct_rate)
        ):
            reasons.append("random correct sample")
        if not reasons:
            continue
        lab = s.label
        out.append(
            QueueItem(
                repo=v.repo,
                run_id=v.run_id,
                run_url=v.run_url or f"https://github.com/{v.repo}/actions/runs/{v.run_id}",
                provider=v.provider,
                reasons=reasons,
                verdict_class=v.truth_class,
                verdict_commit=v.commit,
                verdict_rule=v.rule,
                rules_class=r_cls,
                label_class=lab.truth_class if lab else None,
                label_commit=lab.commit if lab else None,
                label_reason=lab.reason if lab else "pending",
            )
        )
    order = {"labelled wrong": 0, "disagrees with rules": 1, "random correct sample": 2}
    return sorted(out, key=lambda q: (order[q.reasons[0]], q.repo, q.run_id, q.provider))


def _cell(text: str | None) -> str:
    return (text or "").replace("|", "\\|").replace("\n", " ")


def queue_markdown(items: Sequence[QueueItem]) -> str:
    if not items:
        return "The review queue is empty.\n"
    lines = [
        f"{len(items)} verdicts to review. Record each with "
        "`rootcause monitor promote RUN_ID --verdict right|wrong|uncertain --note TEXT`.",
        "",
        "| run | provider | why | verdict | rules | automatic label | label rule's reason |",
        "|---|---|---|---|---|---|---|",
    ]
    for q in items:
        verdict = q.verdict_class or "no answer"
        if q.verdict_commit:
            verdict += f" {q.verdict_commit[:10]}"
        if q.verdict_rule:
            verdict += f" ({q.verdict_rule})"
        label = q.label_class or ("dropped" if q.label_reason != "pending" else "pending")
        if q.label_commit:
            label += f" {q.label_commit[:10]}"
        lines.append(
            f"| [{q.repo}#{q.run_id}]({q.run_url}) | {q.provider} | {', '.join(q.reasons)} "
            f"| {_cell(verdict)} | {q.rules_class or '-'} | {_cell(label)} "
            f"| {_cell(q.label_reason)} |"
        )
    return "\n".join(lines) + "\n"


# --- 2. Promote: a review becomes a benchmark truth ------------------------------------

DEFAULT_CATEGORY: dict[TruthClass, str] = {
    "change": "bad_code_deploy",
    "not_change": "infrastructure",
}
CHANGE_CATEGORIES = {"bad_code_deploy", "config_change"}
NOT_CHANGE_CATEGORIES = {"infrastructure", "dependency_failure"}


class ReviewedTruth(BaseModel):
    truth_class: TruthClass
    category: str
    commit: str | None  # full or short sha, for a change truth
    label_source: Literal["rule", "rerun", "review"]
    category_defaulted: bool = False


def reviewed_truth(review: LiveReview, label: LiveLabel | None) -> ReviewedTruth | str:
    """The truth a review states, or why there is none. "right" takes the automatic label;
    "wrong" takes what the reviewer wrote; "uncertain" has no truth and is never promoted."""
    if review.verdict == "uncertain":
        return "the review is uncertain: nothing to promote"
    if review.verdict == "right":
        if label is None or label.truth_class is None:
            return "there is no automatic label to call right; review it as wrong with a truth"
        cls, commit, category = label.truth_class, label.commit, label.category or review.category
        source: Literal["rule", "rerun", "review"] = (
            "rerun" if label.reason.startswith("a rerun") else "rule"
        )
    else:
        if review.truth_class is None:
            return "a wrong label needs the reviewed truth: give --truth-class"
        cls, commit, category = review.truth_class, review.commit, review.category
        source = "review"
    defaulted = category is None
    category = category or DEFAULT_CATEGORY[cls]
    allowed = CHANGE_CATEGORIES if cls == "change" else NOT_CHANGE_CATEGORIES
    if category not in allowed:
        return f"category {category} is not a {cls} category ({', '.join(sorted(allowed))})"
    if cls == "change" and not commit:
        return "a change truth needs the guilty commit: give --commit"
    if cls == "not_change":
        commit = None
    return ReviewedTruth(
        truth_class=cls,
        category=category,
        commit=commit,
        label_source=source,
        category_defaulted=defaulted,
    )


# --- 3. Versioned freeze -----------------------------------------------------------------

Split = Literal["train", "heldout"]


class ManifestCase(BaseModel):
    id: str
    repo: str
    split: Split
    truth_class: TruthClass
    path: str  # the case directory, relative to the repository root
    sha256: str  # of every file in the case directory, see adapters/benchmark_versions
    added_in: int  # the version that first froze it


class Manifest(BaseModel):
    version: int
    previous: int | None
    cases: list[ManifestCase]

    def split(self, name: Split) -> list[ManifestCase]:
        return [c for c in self.cases if c.split == name]

    def repo_splits(self) -> dict[str, Split]:
        return {c.repo.lower(): c.split for c in self.cases}


class PoolCase(BaseModel):
    """A case that can enter a version: a frozen case, or a reviewed candidate."""

    id: str
    repo: str
    truth_class: TruthClass
    path: str
    sha256: str
    split: Split | None = None  # set only for the first version's seed cases


class VersionError(ValueError):
    pass


def plan_version(
    previous: Manifest | None,
    new: Sequence[PoolCase],
    *,
    train_repos: Iterable[str] = (),
) -> Manifest:
    """The next version. Every case of `previous` keeps its split and its hash. A new case
    from a repository already in a split goes to that split, so splits stay disjoint by
    repository. A new repository goes to the held-out split unless `train_repos` names it.
    A new case with a seed split (the first version) keeps that split.

    Raises VersionError when a frozen case changed, an id repeats, or a repository would
    sit in both splits."""
    number = (previous.version + 1) if previous else 1
    cases = list(previous.cases) if previous else []
    repo_split = previous.repo_splits() if previous else {}
    seen = {c.id for c in cases}
    to_train = {r.lower() for r in train_repos}
    clash = sorted(r for r in to_train if repo_split.get(r) == "heldout")
    if clash:
        raise VersionError(
            f"repositories already in the held-out split cannot move to train: {clash}"
        )
    for c in sorted(new, key=lambda c: c.id):
        if c.id in seen:
            raise VersionError(f"{c.id} is already in version {number - 1}")
        repo = c.repo.lower()
        split: Split = (
            c.split or repo_split.get(repo) or ("train" if repo in to_train else "heldout")
        )
        if repo_split.get(repo, split) != split:
            raise VersionError(f"{c.id}: {c.repo} is in {repo_split[repo]}, not {split}")
        repo_split[repo] = split
        seen.add(c.id)
        cases.append(
            ManifestCase(
                id=c.id,
                repo=c.repo,
                split=split,
                truth_class=c.truth_class,
                path=c.path,
                sha256=c.sha256,
                added_in=number,
            )
        )
    cases.sort(key=lambda c: (c.split, c.id))
    return Manifest(version=number, previous=previous.version if previous else None, cases=cases)


def check_frozen(previous: Manifest, current: Manifest) -> list[str]:
    """Why `current` breaks the freeze of `previous`: a case dropped, moved or changed."""
    now = {c.id: c for c in current.cases}
    problems = []
    for c in previous.cases:
        later = now.get(c.id)
        if later is None:
            problems.append(f"{c.id}: dropped")
        elif later.split != c.split:
            problems.append(f"{c.id}: moved from {c.split} to {later.split}")
        elif later.sha256 != c.sha256:
            problems.append(f"{c.id}: content changed")
    return problems


def tree_hash(files: Iterable[tuple[str, bytes]]) -> str:
    """One hash for a case directory: each file's relative path and bytes, in path order."""
    h = hashlib.sha256()
    for name, data in sorted(files):
        h.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
    return h.hexdigest()


# --- 4. The gate ---------------------------------------------------------------------------

# Fixed in advance: finetune/PREREGISTRATION.md, "Decision rules". Changing these is a
# change to the pre-registration and must be recorded there as a deviation first.
GateVerdict = Literal["promote", "keep current"]


class GateCheck(BaseModel):
    name: str
    ok: bool
    detail: str


class GateDecision(BaseModel):
    verdict: GateVerdict
    checks: list[GateCheck]


def _ci(r: DiffReport) -> str:
    return f"{r.gap:+.1f} points, 95% interval {r.gap_low:+.1f} to {r.gap_high:+.1f}"


def decide(
    overall: DiffReport,
    by_class: Mapping[str, DiffReport],
    *,
    grader_can_fail: bool | None = None,
) -> GateDecision:
    """Promote the candidate (side B) over the current adapter (side A) only if:

    1. its balanced accuracy (mean of the per-class pass rates) is higher;
    2. the 95% interval of the paired gap over all held-out cases is above 0;
    3. no class has a 95% interval of the paired gap that is completely below 0;
    4. the grader can still fail (every mutant killed), when that check ran.

    A class with no cases in the held-out split fails rule 3: a gate that cannot see a
    class cannot clear it."""
    checks: list[GateCheck] = []
    rates_a = [r.a.pass_rate for r in by_class.values()]
    rates_b = [r.b.pass_rate for r in by_class.values()]
    if rates_a:
        bal_a, bal_b = sum(rates_a) / len(rates_a), sum(rates_b) / len(rates_b)
        checks.append(
            GateCheck(
                name="balanced accuracy higher",
                ok=bal_b > bal_a,
                detail=f"current {bal_a:.1%}, candidate {bal_b:.1%}",
            )
        )
    else:
        checks.append(GateCheck(name="balanced accuracy higher", ok=False, detail="no classes"))
    checks.append(
        GateCheck(name="paired interval above 0", ok=overall.gap_low > 0, detail=_ci(overall))
    )
    for cls in ("change", "not_change"):
        r = by_class.get(cls)
        if r is None:
            checks.append(
                GateCheck(name=f"{cls} not below 0", ok=False, detail="no held-out cases")
            )
        else:
            checks.append(GateCheck(name=f"{cls} not below 0", ok=r.gap_high >= 0, detail=_ci(r)))
    if grader_can_fail is not None:
        checks.append(
            GateCheck(
                name="grader can fail",
                ok=grader_can_fail,
                detail="every grader mutant killed" if grader_can_fail else "a mutant survived",
            )
        )
    verdict: GateVerdict = "promote" if all(c.ok for c in checks) else "keep current"
    return GateDecision(verdict=verdict, checks=checks)


def gate_markdown(d: GateDecision) -> str:
    lines = [f"### Gate: {d.verdict}", "", "| rule | ok | detail |", "|---|---|---|"]
    lines += [f"| {c.name} | {'yes' if c.ok else 'no'} | {c.detail} |" for c in d.checks]
    return "\n".join(lines) + "\n"
