"""The gated loop: propose a change from live evidence, judge it on cases nobody has read.

Two steps, both free (docs/loop.md):

1. Propose. `RuleLifecycle` reads the ledger and computes each triage rule's live precision
   on labelled breaks where that rule fired first, held or answering, with its Wilson
   interval. Under docs/rules-stop-rule-prereg.md it proposes `answers` for a held rule whose
   lower bound reaches the bar, and `abstains` for an answering rule whose lower bound falls
   below it. Evidence comes only from dev-side repositories and from breaks that failed before
   the gate set's month, so neither part of the gate set informs the change.
2. Gate. The change is judged on the newest frozen set's test part only, with the paired
   comparison of `rootcause diff`: each side is the ladder's answer on a case under one set
   of states, the rule's finding where it answers, the ladder's recorded model answer
   where it abstains. Outcomes: better, regression, insufficient. A test part is read once
   per kind of change.

A model-backed proposer (a brief edit, a new rule) would implement `Proposer`. None is built:
the owner's rule is zero spend, and such a proposer costs a model call per proposal plus
whatever the change needs to be judged (docs/loop.md, "The seam").
"""

import re
from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import Literal, Protocol

from pydantic import BaseModel

from rootcause.application.diff import DiffReport, RunRecord, compare
from rootcause.application.freeze import FrozenCase, Side, label_source, side
from rootcause.application.monitor import Key, LiveLabel, LiveVerdict, Scored, key
from rootcause.application.stats import wilson
from rootcause.application.triage import State

# Wilson lower bound a rule needs to answer: docs/rules-stop-rule-prereg.md. This gate is the
# authoritative one for rule states (STATES). conformal.py's exact-binomial certification is a
# separate, pre-registered analysis (docs/conformal-prereg.md) that does not set any state.
BAR = 0.95
# Label sources that are not independent evidence for a rule. The miner's environment pattern
# is a copy of the `environment` rule's, so a label it gave agrees with the rule by construction.
NOT_EVIDENCE: dict[str, set[str]] = {"environment": {"environment"}}
EVIDENCE_SIDES: frozenset[Side] = frozenset({"dev"})

Outcome = Literal["better", "regression", "insufficient"]


def all_correct_needed(bar: float = BAR) -> int:
    """Breaks a rule must be right on, with no error, for its lower bound to reach the bar."""
    n = 1
    while wilson(n, n)[0] < bar:
        n += 1
    return n


def _correct(v: LiveVerdict, lab: LiveLabel, truth_class: str | None, commit: str | None) -> bool:
    as_answer = v.model_copy(update={"truth_class": truth_class, "commit": commit})
    return Scored(verdict=as_answer, label=lab).correct is True


class RuleEvidence(BaseModel):
    rule: str
    state: State
    n: int  # labelled breaks where the rule fired first, sources that count only
    correct: int
    excluded: int  # labelled breaks left out because their label source is not evidence
    low: float
    high: float
    proposed: State


class Proposal(BaseModel):
    kind: str  # "states" here; a brief or rule-code change names its own kind
    changes: dict[str, State]
    evidence: list[RuleEvidence]
    cutoff: datetime | None  # evidence breaks failed before this; None: no gate set yet
    sides: list[Side]
    summary: str

    def markdown(self) -> str:
        lines = [
            f"### Rule lifecycle ({self.kind})",
            "",
            self.summary,
            "",
            "| rule | state | labelled breaks fired | right | precision (Wilson 95%) "
            "| left out (label source) | proposed |",
            "|---|---|---|---|---|---|---|",
        ]
        for e in self.evidence:
            rate = f"{e.correct / e.n:.0%} ({e.low:.0%} to {e.high:.0%})" if e.n else "n/a"
            lines.append(
                f"| {e.rule} | {e.state} | {e.n} | {e.correct} | {rate} | {e.excluded} "
                f"| {e.proposed} |"
            )
        cut = f"failed before {self.cutoff:%Y-%m-%d}" if self.cutoff else "any date"
        lines += [
            "",
            f"Evidence: labelled breaks in {', '.join(self.sides)}-side repositories, {cut}. "
            f"A rule answers at a Wilson lower bound of {BAR:.0%} or more "
            f"({all_correct_needed()} right of {all_correct_needed()} at the least).",
        ]
        return "\n".join(lines)


class Proposer(Protocol):
    """The seam for a proposer. `RuleLifecycle` is the only one built; a model-backed one
    would read the dev parts and the ledger the same way and return a `Proposal` of its own
    kind, judged by the same gate."""

    def propose(self, verdicts: Sequence[LiveVerdict], labels: Sequence[LiveLabel]) -> Proposal: ...


def _latest_labels(labels: Sequence[LiveLabel]) -> dict[Key, LiveLabel]:
    out: dict[Key, LiveLabel] = {}
    for lab in sorted(labels, key=lambda x: x.labelled_at):
        out[key(lab)] = lab
    return out


def _findings(verdicts: Sequence[LiveVerdict]) -> dict[Key, LiveVerdict]:
    """Per break, the latest verdict that records which rule fired."""
    out: dict[Key, LiveVerdict] = {}
    for v in sorted(verdicts, key=lambda x: x.triaged_at):
        if v.finding is not None:
            out[key(v)] = v
    return out


class RuleLifecycle:
    def __init__(
        self,
        states: Mapping[str, State],
        *,
        cutoff: datetime | None = None,
        sides: Collection[Side] = EVIDENCE_SIDES,
    ) -> None:
        self.states, self.cutoff, self.sides = dict(states), cutoff, sorted(sides)

    def propose(self, verdicts: Sequence[LiveVerdict], labels: Sequence[LiveLabel]) -> Proposal:
        latest = _latest_labels(labels)
        tally = {r: [0, 0, 0] for r in self.states}  # n, correct, excluded
        for k, v in _findings(verdicts).items():
            lab = latest.get(k)
            f = v.finding
            if lab is None or lab.truth_class is None or f is None or f.rule not in tally:
                continue
            if side(v.repo) not in self.sides:
                continue
            if self.cutoff is not None and v.failed_at >= self.cutoff:
                continue
            if label_source(lab.reason) in NOT_EVIDENCE.get(f.rule, set()):
                tally[f.rule][2] += 1
                continue
            tally[f.rule][0] += 1
            tally[f.rule][1] += _correct(v, lab, f.truth_class, f.commit)
        evidence: list[RuleEvidence] = []
        for rule, (n, correct, excluded) in tally.items():
            low, high = wilson(correct, n)
            state = self.states[rule]
            proposed: State = state
            if state == "abstains" and n and low >= BAR:
                proposed = "answers"
            elif state == "answers" and n and low < BAR:
                proposed = "abstains"
            evidence.append(
                RuleEvidence(rule=rule, state=state, n=n, correct=correct, excluded=excluded,
                             low=low, high=high, proposed=proposed)
            )  # fmt: skip
        changes = {e.rule: e.proposed for e in evidence if e.proposed != e.state}
        need = all_correct_needed()
        summary = (
            ", ".join(f"{r} to {s}" for r, s in changes.items())
            if changes
            else (
                f"No change: insufficient n. Largest n is "
                f"{max((e.n for e in evidence), default=0)}; a held rule needs at least {need} "
                "labelled breaks, all right, to answer."
            )
        )
        return Proposal(
            kind="states", changes=changes, evidence=evidence, cutoff=self.cutoff,
            sides=list(self.sides), summary=summary,
        )  # fmt: skip


def flip_states(source: str, changes: Mapping[str, State]) -> str:
    """triage.py with the STATES entries of `changes` set, and nothing else touched."""
    for rule, state in changes.items():
        pattern = re.compile(rf'^(\s*"{re.escape(rule)}": )"(?:answers|abstains)",$', re.M)
        source, n = pattern.subn(rf'\g<1>"{state}",', source)
        if n != 1:
            raise ValueError(f"STATES has no single line for {rule!r}")
    return source


# --- Gate ------------------------------------------------------------------------------------


class GateReading(BaseModel):
    """One look at a frozen test part. Appended to the gate log whatever the outcome."""

    at: datetime
    set: str  # YYYY-MM
    kind: str
    changes: dict[str, State]
    evidence_cutoff: datetime | None
    outcome: Outcome
    cases: int  # in the test part
    usable: int  # with an answer on both sides
    unusable: dict[str, int] = {}
    report: DiffReport | None = None
    needed: str  # what an `insufficient` reading needs; empty otherwise

    def markdown(self) -> str:
        head = f"### Gate on {self.set} test part: {self.outcome}"
        lines = [head, "", f"{self.usable} of {self.cases} cases usable."]
        for why, k in sorted(self.unusable.items()):
            lines.append(f"- {k} left out: {why}")
        if r := self.report:
            lines.append(
                f"Gap {r.gap:+.1f} points ({r.gap_low:+.1f} to {r.gap_high:+.1f}), "
                f"{r.b_wins} better, {r.a_wins} worse, sign p = {r.sign_p:.3f}."
            )
        if self.needed:
            lines.append(self.needed)
        return "\n".join(lines)


def _ladder_answer(
    states: Mapping[str, State], finding: LiveVerdict | None, model: LiveVerdict | None
) -> tuple[str | None, str | None] | str:
    """What the ladder says on one break under `states`: the first rule's finding when that
    rule answers, else the model rung's recorded answer. A string says why there is none."""
    f = finding.finding if finding else None
    if f is not None and states.get(f.rule) == "answers":
        return f.truth_class, f.commit
    if model is None:
        return "no ladder verdict recorded"
    if model.rung not in ("cheap", "strong"):
        return "the model did not run: a rule answered when the break was triaged"
    return model.truth_class, model.commit


def gate(
    cases: Sequence[FrozenCase],
    verdicts: Sequence[LiveVerdict],
    *,
    set_month: str,
    baseline: Mapping[str, State],
    proposal: Proposal,
    log: Sequence[GateReading],
    now: datetime,
) -> GateReading:
    """Judges `proposal` on one frozen test part. Refuses a second look at the same set for
    the same kind of change, and a set whose month the proposal's evidence reached into."""
    if any(r.set == set_month and r.kind == proposal.kind for r in log):
        raise ValueError(f"the {set_month} test part was already read for a {proposal.kind} change")
    start = datetime.fromisoformat(f"{set_month}-01T00:00:00+00:00")
    if proposal.cutoff is None or proposal.cutoff > start:
        raise ValueError(f"the proposal's evidence is not all before {set_month}")
    candidate = {**baseline, **proposal.changes}
    findings = _findings(verdicts)
    models = {
        key(v): v
        for v in sorted(verdicts, key=lambda x: x.triaged_at)
        if v.provider.startswith("ladder")
    }
    tests = [c for c in cases if c.side == "test"]
    sides: tuple[list[RunRecord], list[RunRecord]] = ([], [])
    unusable: dict[str, int] = {}
    for c in tests:
        k = (c.repo, c.run_id)
        lab = LiveLabel(repo=c.repo, run_id=c.run_id, labelled_at=c.labelled_at,
                        truth_class=c.truth_class, commit=c.commit, reason=c.reason)  # fmt: skip
        answers = [_ladder_answer(s, findings.get(k), models.get(k)) for s in (baseline, candidate)]
        why = next((a for a in answers if isinstance(a, str)), None)
        if why is not None:
            unusable[why] = unusable.get(why, 0) + 1
            continue
        anchor = findings.get(k) or models[k]
        for out, a in zip(sides, answers, strict=True):
            assert not isinstance(a, str)
            out.append(RunRecord(case=c.id, passed=_correct(anchor, lab, *a),
                                 truth_class=c.truth_class))  # fmt: skip
    usable = len(sides[0])
    reading = GateReading(
        at=now, set=set_month, kind=proposal.kind, changes=proposal.changes,
        evidence_cutoff=proposal.cutoff, outcome="insufficient", cases=len(tests),
        usable=usable, unusable=unusable,
        needed=f"Needs at least 2 usable test cases to compare; has {usable}.",
    )  # fmt: skip
    if usable < 2:
        return reading
    report = compare(("baseline", sides[0]), ("candidate", sides[1]))
    if report.verdict != "no_difference":
        outcome: Outcome = "better" if report.verdict == "b_better" else "regression"
        return reading.model_copy(update={"outcome": outcome, "report": report, "needed": ""})
    differ = report.a_wins + report.b_wins
    if report.cases_for_gap:
        needed = (
            f"No detectable difference at n = {usable}: about {report.cases_for_gap} cases "
            f"would detect a gap of {abs(report.gap):.1f} points."
        )
    elif differ:
        # Every differing case points one way: the sign test needs 6 to reach p < 0.05.
        needed = f"{differ} cases differ, all one way; the sign test needs at least 6."
    else:
        needed = f"No case differs between the two sides at n = {usable}."
    return reading.model_copy(update={"report": report, "needed": needed})
