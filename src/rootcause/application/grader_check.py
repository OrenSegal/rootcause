"""Can the class grader still fail? Mutation testing of the grader, after litmus's rules.

The gate (application/flywheel.decide) trusts `application/evals.grade`. A gate on a
grader that passes wrong answers proves nothing. This check builds, for each case, the
answer the truth calls right (the oracle) and five wrong answers (the mutants). The oracle
must pass every case. Each mutant must fail at least one case the oracle passed:
`application/mutation.verdicts` calls that a kill. A mutant that is never killed survived,
and the grader cannot tell that defect from a right answer.

No model is called. The answers are built from each case's truth and telemetry.
"""

from collections.abc import Callable, Sequence

from pydantic import BaseModel

from rootcause.application.agent import RunResult
from rootcause.application.evals import grade
from rootcause.application.mutation import MutantResult, verdicts
from rootcause.application.sweep import Row
from rootcause.domain.answers import Diagnosis, Outcome
from rootcause.domain.scenario import Case, category_class

INVENTED = "invented-evidence-0"
ORACLE = "oracle"

# A mutant answer for one case, or None when the defect does not apply to it.
Mutant = Callable[[Case, Diagnosis], tuple[Diagnosis | None, int] | None]


def _diagnosis(case: Case, category: str, evidence: list[str]) -> Diagnosis:
    truth = case.scenario.truth
    assert truth is not None
    return Diagnosis.model_validate(
        {
            "category": category,
            "service": truth.service,
            "summary": "built by the grader check",
            "evidence": evidence,
            "recommended_action": "none",
            "confidence": 1.0,
        }
    )


def oracle(case: Case) -> Diagnosis:
    truth = case.scenario.truth
    assert truth is not None
    return _diagnosis(case, truth.category, truth.required_evidence_any[:1])


def _flip_class(case: Case, right: Diagnosis) -> tuple[Diagnosis | None, int] | None:
    store = case.store
    if category_class(right.category) == "change":
        if not store.logs:
            return None
        return _diagnosis(case, "infrastructure", [store.logs[0].id]), 1
    if not store.deploys:
        return None
    return _diagnosis(case, "bad_code_deploy", [store.deploys[0].id]), 1


def _wrong_commit(case: Case, right: Diagnosis) -> tuple[Diagnosis | None, int] | None:
    if category_class(right.category) != "change":
        return None
    others = [d.id for d in case.store.deploys if d.id not in right.evidence]
    if not others:
        return None
    return right.model_copy(update={"evidence": others[:1]}), 1


def _invented(case: Case, right: Diagnosis) -> tuple[Diagnosis | None, int] | None:
    return right.model_copy(update={"evidence": [*right.evidence, INVENTED]}), 1


def _no_tools(case: Case, right: Diagnosis) -> tuple[Diagnosis | None, int] | None:
    return right, 0


def _no_answer(case: Case, right: Diagnosis) -> tuple[Diagnosis | None, int] | None:
    return None, 1


MUTANTS: dict[str, Mutant] = {
    "flip the class": _flip_class,
    "blame another commit": _wrong_commit,
    "cite an invented id": _invented,
    "answer without looking": _no_tools,
    "give no answer": _no_answer,
}


def _row(config: str, case: Case, answer: Diagnosis | None, tool_calls: int) -> Row:
    result = RunResult[Diagnosis](
        run_id=f"{config}-{case.scenario.id}",
        agent="grader-check",
        outcome=Outcome.ANSWERED if answer is not None else Outcome.NO_ANSWER,
        answer=answer,
        steps=1,
        tool_calls=[],
        cost_usd=0.0,
        wall_ms=0.0,
    )
    g = grade(case, result, provider=config, mode="single", tool_calls=tool_calls)
    return Row(config=config, scenario_id=case.scenario.id, rep=0, grade=g)


class GraderCheck(BaseModel):
    cases: int
    oracle_passed: int
    mutants: list[MutantResult]

    @property
    def can_fail(self) -> bool:
        """The oracle passes every case and every mutant is killed."""
        return (
            self.cases > 0
            and self.oracle_passed == self.cases
            and all(m.verdict == "killed" for m in self.mutants)
        )

    def markdown(self) -> str:
        head = "yes" if self.can_fail else "no"
        lines = [
            f"### Can the grader fail? {head}",
            "",
            f"Oracle answers passed {self.oracle_passed} of {self.cases} cases.",
            "",
            "| mutant | verdict | cases run | killed by (first 3) |",
            "|---|---|---|---|",
        ]
        lines += [
            f"| {m.name} | {m.verdict} | {m.runs} | {', '.join(m.killed_by[:3]) or '-'} |"
            for m in self.mutants
        ]
        return "\n".join(lines) + "\n"


def check(cases: Sequence[Case], mutants: dict[str, Mutant] | None = None) -> GraderCheck:
    """Grade the oracle and each mutant on every case with a truth."""
    mutants = MUTANTS if mutants is None else mutants
    graded = [c for c in cases if c.scenario.truth is not None]
    baseline = [_row(ORACLE, c, oracle(c), 1) for c in graded]
    rows: list[Row] = []
    for name, mutate in mutants.items():
        for c in graded:
            built = mutate(c, oracle(c))
            if built is not None:
                rows.append(_row(name, c, *built))
    return GraderCheck(
        cases=len(graded),
        oracle_passed=sum(r.grade.passed for r in baseline),
        mutants=list(verdicts(baseline, rows, [], list(mutants)).values()),
    )
