"""One CI case as one prompt, for single-shot models: a fine-tuned small model, or its base.

The dataset builder (`scripts/ft_build_dataset.py`) and the serving engine
(`adapters/openai_compat.py`) both call `render`, so the model sees the same text in
training and in evaluation. The answer is a small JSON object, `{"class": ..., "commit": ...}`.
The grader reads only the class and, for a change, the commit, so the engine fills the
rest of the `Diagnosis` from the case (see `to_diagnosis`).
"""

import json
import re
from collections.abc import Sequence

from rootcause.application.triage import (
    failed_jobs,
    failed_steps,
    failing_lines,
    jobs,
    root_span,
)
from rootcause.domain.answers import Diagnosis
from rootcause.domain.scenario import Case, Category, GroundTruth, TruthClass, category_class
from rootcause.domain.telemetry import Deploy, LogLine, Span

MAX_LINES = 40
MAX_LINE_CHARS = 200
MAX_COMMITS = 20
MAX_FILES = 15
NOT_CHANGE_EVIDENCE = 3

SYSTEM = (
    "You triage failed CI runs. Decide whether a commit under test caused the failure "
    '("change") or something else did, such as a flaky test, the network, the runner or an '
    'upstream release ("not_change"). Reply with JSON only: '
    '{"class": "change" | "not_change", "commit": "<commit id>" | null}. '
    "For change, commit is the id of the guilty commit as listed. For not_change, commit is null."
)


def _short(text: str) -> str:
    text = " ".join(text.split())
    return text if len(text) <= MAX_LINE_CHARS else text[: MAX_LINE_CHARS - 3] + "..."


def shown_lines(case: Case) -> list[LogLine]:
    """The failing log lines the prompt shows, in order."""
    return failing_lines(case.store.logs, case.store.spans)[:MAX_LINES]


def _jobs(spans: Sequence[Span]) -> list[str]:
    failed = {j.span_id for j in failed_jobs(spans)}
    out = []
    for job in jobs(spans):
        if job.span_id in failed:
            steps = ", ".join(failed_steps(spans, job)) or "no step marked"
            out.append(f"- FAILED {job.name} (failed steps: {steps})")
        else:
            out.append(f"- passed {job.name}")
    return out


def _commits(deploys: Sequence[Deploy]) -> list[str]:
    out = []
    for d in deploys[:MAX_COMMITS]:
        files = ", ".join(d.files[:MAX_FILES]) + (" ..." if len(d.files) > MAX_FILES else "")
        out.append(f"- {d.id} {_short(d.summary)}\n  files: {files or 'none'}")
    if len(deploys) > MAX_COMMITS:
        out.append(f"- ... {len(deploys) - MAX_COMMITS} more commits not shown")
    return out


def render(case: Case) -> str:
    store = case.store
    root = root_span(store.spans)
    lines = shown_lines(case)
    parts = [
        f"Run: {_short(root.name) if root else case.scenario.alert.summary}",
        "",
        "Jobs:",
        *(_jobs(store.spans) or ["- none recorded"]),
        "",
        f"Commits under test ({len(store.deploys)}):",
        *(_commits(store.deploys) or ["- none"]),
        "",
        f"Failing log lines ({len(lines)} shown):",
        *([f"[{x.id}] {x.service}: {_short(x.message)}" for x in lines] or ["- none found"]),
    ]
    return "\n".join(parts)


def target(case: Case) -> str:
    """The answer a perfect model gives, from the truth. Raises for a case without one."""
    truth: GroundTruth | None = case.scenario.truth
    if truth is None:
        raise ValueError(f"{case.scenario.id} has no truth")
    cls = category_class(truth.category)
    commits = {d.id for d in case.store.deploys}
    commit = next((e for e in truth.required_evidence_any if e in commits), None)
    if cls == "change" and commit is None:
        raise ValueError(f"{case.scenario.id}: change truth cites no commit under test")
    return json.dumps({"class": cls, "commit": commit if cls == "change" else None})


JSON_OBJECT = re.compile(r"\{.*?\}", re.DOTALL)


def parse(text: str) -> tuple[TruthClass, str | None] | None:
    """The first JSON object in a reply with a valid class, or None."""
    for match in JSON_OBJECT.finditer(text):
        try:
            data = json.loads(match[0])
        except json.JSONDecodeError:
            continue
        if not isinstance(data, dict) or data.get("class") not in ("change", "not_change"):
            continue
        commit = data.get("commit")
        return data["class"], commit if isinstance(commit, str) and commit else None
    return None


def to_diagnosis(case: Case, cls: TruthClass, commit: str | None) -> Diagnosis | None:
    """A change answer must name a listed commit, or it is no answer. A prefix of a listed
    id counts, since small models shorten hashes. A not_change answer cites the failing
    lines the prompt showed, or the failed jobs when no line was found."""
    store = case.store
    service = store.deploys[0].service if store.deploys else case.scenario.alert.service
    if cls == "change":
        ids = [d.id for d in store.deploys]
        hit = commit if commit in ids else None
        if hit is None and commit and len(commit) >= 7:
            matches = [i for i in ids if i.startswith(commit) or commit.startswith(i)]
            hit = matches[0] if len(matches) == 1 else None
        if hit is None:
            return None
        return Diagnosis(
            category=Category.BAD_CODE_DEPLOY, service=service,
            summary=f"commit {hit} under test caused the failure",
            evidence=[hit], recommended_action="Fix the named commit.", confidence=0.5,
        )  # fmt: skip
    evidence = [x.id for x in shown_lines(case)[:NOT_CHANGE_EVIDENCE]] or [
        j.span_id for j in failed_jobs(store.spans)
    ]
    if not evidence:
        return None
    return Diagnosis(
        category=Category.INFRASTRUCTURE, service=service,
        summary="the change under test did not cause the failure",
        evidence=evidence, recommended_action="Re-run the job.", confidence=0.5,
    )  # fmt: skip
