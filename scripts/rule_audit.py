"""Rule-answer audit and ladder-loss attribution for the CI benchmark, no model calls.

    uv run python scripts/rule_audit.py > docs/rule-audit-tables.md   # about 10 minutes

Reads benchmarks/ci/labels.csv, runs the triage rules in memory on benchmarks/ci/dev and
benchmarks/ci/test (free, deterministic, writes nothing), and replays the ladder from the
finished sweep results/sweeps/ci-test-2026-11-23 the same way `rootcause ladder` does,
then replays it again under counterfactual rule and escalation policies. Published files
are only read.

Intervals: Wilson on cases (a rule's answer is the same on every repeat, so repeats add
nothing), and a cluster bootstrap that resamples repositories, seed 0, 10,000 draws.
"""

import asyncio
import csv
import json
import random
import sys
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from rootcause import composition
from rootcause.adapters.rules import RulesEngine
from rootcause.application.ladder import Attempt, Replay, climb
from rootcause.application.stats import cluster_bootstrap, wilson
from rootcause.application.triage import ALL_ANSWER, STATES, State, rule_of
from rootcause.domain.answers import Outcome
from rootcause.domain.scenario import category_class

ROOT = Path(__file__).resolve().parent.parent
SWEEP = ROOT / "results" / "sweeps" / "ci-test-2026-11-23"
CHEAP, STRONG = "haiku-5.5-high-cite", "opus-5.5-high-cite"
SEED, DRAWS = 0, 10_000
STOP_LOWER = 0.95  # stop rule: a rule keeps answering only if Wilson lower >= this on both splits
STARLETTE = "encode/starlette"


@dataclass(frozen=True)
class RuleCase:
    case: str
    repo: str
    source: str  # label_source in labels.csv
    truth: str  # change / not_change
    rule: str  # rule that fired, or "abstain"
    said: str | None  # class the rule answered
    passed: bool


async def rule_cases(split: str, labels: dict[str, dict[str, str]]) -> list[RuleCase]:
    out = []
    for path in composition.discover(ROOT / "benchmarks" / "ci" / split):
        case = composition.load_case(path)
        sid = case.scenario.id
        run = await composition.investigate(
            case, RulesEngine(ALL_ANSWER), events=composition.open_events(), budget_usd=0.0
        )
        answer = run.result.answer if run.result.outcome is Outcome.ANSWERED else None
        lab = labels[sid]
        out.append(
            RuleCase(
                case=sid, repo=lab["repo"], source=lab["label_source"], truth=lab["class"],
                rule=(rule_of(answer.summary) or "?") if answer else "abstain",
                said=category_class(answer.category) if answer else None,
                passed=run.grade.passed,
            )
        )  # fmt: skip
    return out


def by_repo(items: Sequence[tuple[str, bool]]) -> list[list[bool]]:
    groups: dict[str, list[bool]] = defaultdict(list)
    for repo, ok in items:
        groups[repo].append(ok)
    return [groups[r] for r in sorted(groups)]


def precision_row(label: str, cases: Sequence[RuleCase]) -> str:
    n, k = len(cases), sum(c.passed for c in cases)
    if not n:
        return f"| {label} | 0 | - | - | - | - |"
    lo, hi = wilson(k, n)
    blo, bhi = cluster_bootstrap(by_repo([(c.repo, c.passed) for c in cases]), DRAWS, SEED)
    repos = len({c.repo for c in cases})
    small = " (small n)" if n < 20 else ""
    return (
        f"| {label} | {n}{small} | {k} ({k / n:.0%}) | {lo:.0%} to {hi:.0%} "
        f"| {blo:.0%} to {bhi:.0%} ({repos} repos) | {'yes' if lo >= STOP_LOWER else 'no'} |"
    )


PRECISION_HEAD = [
    "| answers | cases | right | Wilson 95% | repo bootstrap 95% | Wilson lower >= 95% |",
    "|---|---|---|---|---|---|",
]


def rule_section(title: str, cases: list[RuleCase]) -> tuple[list[str], dict[str, float]]:
    answered = [c for c in cases if c.rule != "abstain"]
    wrong = [c for c in answered if not c.passed]
    lines = [
        f"### {title}",
        "",
        f"Rules answered {len(answered)} of {len(cases)} cases, wrong on {len(wrong)}.",
        "Wrong answers by (truth, said): "
        + ", ".join(
            f"{t} said {s}: {sum(1 for c in wrong if (c.truth, c.said) == (t, s))}"
            for t, s in sorted({(c.truth, c.said or "") for c in wrong})
        )
        + ".",
        "",
        *PRECISION_HEAD,
    ]
    lowers: dict[str, float] = {}
    for rule in sorted({c.rule for c in answered}):
        mine = [c for c in answered if c.rule == rule]
        lines.append(precision_row(rule, mine))
        lowers[rule] = wilson(sum(c.passed for c in mine), len(mine))[0]
    lines.append(precision_row("all rules", answered))
    for src in sorted({c.source for c in cases}):
        mine = [c for c in cases if c.source == src]
        ans = [c for c in mine if c.rule != "abstain"]
        lines.append(precision_row(f"label source {src} ({len(ans)} of {len(mine)} answered)", ans))
    if any(c.repo == STARLETTE for c in wrong):
        rest = [c for c in answered if c.repo != STARLETTE]
        lines.append(precision_row("all rules, starlette left out", rest))
        for rule in sorted({c.rule for c in rest}):
            lines.append(
                precision_row(f"{rule}, starlette left out", [c for c in rest if c.rule == rule])
            )
    lines += ["", "Wrong answers: " + ", ".join(f"{c.case} ({c.rule})" for c in wrong) + "."]
    srcs = sorted({c.source for c in cases})
    lines += ["", "Right of answered, by rule and label source:", ""]
    lines += ["| rule | " + " | ".join(srcs) + " |", "|---" * (len(srcs) + 1) + "|"]
    for rule in sorted({c.rule for c in answered}):
        cells = []
        for s in srcs:
            mine = [c for c in answered if c.rule == rule and c.source == s]
            cells.append(f"{sum(c.passed for c in mine)} of {len(mine)}" if mine else "-")
        lines.append(f"| {rule} | " + " | ".join(cells) + " |")
    return lines, lowers


# --- ladder -------------------------------------------------------------------

Key = tuple[str, int]


@dataclass
class Ladder:
    truth: dict[str, str]
    repo: dict[str, str]
    rule: dict[str, str]
    rules: dict[str, Attempt]
    cheap: dict[Key, Attempt]
    strong: dict[Key, Attempt]
    keys: list[Key]


async def load_ladder(
    labels: dict[str, dict[str, str]], states: dict[str, State] = ALL_ANSWER
) -> Ladder:
    """The replay's inputs, captured from the repo's own `ladder_replay`. The audit reads
    every rule answering, as published; `states` replays another setting."""
    seen: dict[str, Any] = {}
    real = composition.replay

    def capture(*args: Any) -> Replay:
        _, _, seen["cases"], seen["rules"], seen["cheap"], seen["strong"], _ = args
        return real(*args)

    # shortcut: patches the module to read the replay inputs; upgrade if ladder_replay returns them.
    vars(composition)["replay"] = capture
    try:
        result = await composition.ladder_replay(SWEEP, CHEAP, STRONG, states)
    finally:
        vars(composition)["replay"] = real
    keys = [(s.case, s.rep) for s in result.replay.steps]
    return Ladder(
        truth={c: labels[c]["class"] for c in seen["cases"]},
        repo={c: labels[c]["repo"] for c in seen["cases"]},
        rule=dict((c, r) for c, r, _ in result.rules),
        rules=seen["rules"],
        cheap=seen["cheap"],
        strong=seen["strong"],
        keys=keys,
    )


Outcome_ = tuple[bool, float]  # passed, cost
Policy = Callable[[Ladder, str, int], Outcome_]


def current(lad: Ladder, case: str, rep: int) -> Outcome_:
    s = climb(case, rep, None, lad.rules[case], lad.cheap[case, rep], lad.strong[case, rep])
    return s.passed, s.cost


def rules_abstain_on(pred: Callable[[Ladder, str], bool]) -> Policy:
    """The ladder with the rules abstaining wherever pred holds."""

    def policy(lad: Ladder, case: str, rep: int) -> Outcome_:
        r = lad.rules[case]
        if r.answered and pred(lad, case):
            r = Attempt(passed=False, cost=0.0, answered=False)
        s = climb(case, rep, None, r, lad.cheap[case, rep], lad.strong[case, rep])
        return s.passed, s.cost

    return policy


def perfect_rules(lad: Ladder, case: str, rep: int) -> Outcome_:
    if lad.rules[case].answered:
        return True, 0.0
    return current(lad, case, rep)


def cheap_checks_rules(lad: Ladder, case: str, rep: int) -> Outcome_:
    """Rules answer, the cheap model runs anyway, and disagreement goes to the strong one."""
    if not lad.rules[case].answered:
        return current(lad, case, rep)
    c, s = lad.cheap[case, rep], lad.strong[case, rep]
    if "disagrees_with_rule" in c.flags:
        return s.passed, round(c.cost + s.cost, 6)
    return lad.rules[case].passed, c.cost


def escalate_with(lints: frozenset[str] | None) -> Policy:
    """Rules first; on abstentions the cheap answer goes up when one of `lints` flags it
    or it gave no answer. None escalates nothing (not even a missing answer)."""

    def policy(lad: Ladder, case: str, rep: int) -> Outcome_:
        if lad.rules[case].answered:
            return lad.rules[case].passed, 0.0
        c, s = lad.cheap[case, rep], lad.strong[case, rep]
        if lints is not None and (not c.answered or set(c.flags) & lints):
            return s.passed, round(c.cost + s.cost, 6)
        return c.passed, c.cost

    return policy


def strong_only(lad: Ladder, case: str, rep: int) -> Outcome_:
    s = lad.strong[case, rep]
    return s.passed, s.cost


@dataclass(frozen=True)
class Tally:
    """Per repository: passes and runs per class, and spend."""

    pc: int = 0
    nc: int = 0
    pn: int = 0
    nn: int = 0
    cost: float = 0.0


def tallies(lad: Ladder, policy: Policy) -> dict[str, Tally]:
    acc: dict[str, list[float]] = defaultdict(lambda: [0, 0, 0, 0, 0.0])
    for case, rep in lad.keys:
        ok, cost = policy(lad, case, rep)
        a = acc[lad.repo[case]]
        if lad.truth[case] == "change":
            a[0] += ok
            a[1] += 1
        else:
            a[2] += ok
            a[3] += 1
        a[4] += cost
    return {r: Tally(int(a[0]), int(a[1]), int(a[2]), int(a[3]), a[4]) for r, a in acc.items()}


def balanced(ts: Sequence[Tally]) -> float:
    pc, nc = sum(t.pc for t in ts), sum(t.nc for t in ts)
    pn, nn = sum(t.pn for t in ts), sum(t.nn for t in ts)
    return (pc / nc + pn / nn) / 2


def pooled(ts: Sequence[Tally]) -> float:
    return sum(t.pc + t.pn for t in ts) / sum(t.nc + t.nn for t in ts)


def cost_per_solved(ts: Sequence[Tally]) -> float:
    return sum(t.cost for t in ts) / max(1, sum(t.pc + t.pn for t in ts))


def paired(
    a: dict[str, Tally], b: dict[str, Tally], metric: Callable[[Sequence[Tally]], float]
) -> tuple[float, float, float]:
    """metric(a) - metric(b) and its 95% interval, resampling repositories, same draw
    for both sides. A draw with no run of one class is redrawn."""
    repos = sorted(a)
    rng = random.Random(SEED)
    gaps: list[float] = []
    while len(gaps) < DRAWS:
        pick = rng.choices(repos, k=len(repos))
        try:
            gaps.append(metric([a[r] for r in pick]) - metric([b[r] for r in pick]))
        except ZeroDivisionError:
            continue
    gaps.sort()
    point = metric(list(a.values())) - metric(list(b.values()))
    return point, gaps[int(0.025 * DRAWS)], gaps[int(0.975 * DRAWS) - 1]


def pts(x: tuple[float, float, float]) -> str:
    return f"{100 * x[0]:+.1f} ({100 * x[1]:+.1f} to {100 * x[2]:+.1f})"


async def main() -> None:
    with (ROOT / "benchmarks" / "ci" / "labels.csv").open() as f:
        labels = {r["id"]: r for r in csv.DictReader(f)}
    test = await rule_cases("test", labels)
    dev = await rule_cases("dev", labels)
    out = [
        "<!-- generated by scripts/rule_audit.py; no model calls -->",
        "",
        "## Rule answers",
        "",
        "Right = the rules engine's graded pass (class right and, for a change, the "
        "guilty commit named). Wilson counts cases; the bootstrap resamples repositories "
        f"(seed {SEED}, {DRAWS:,} draws). Stop rule: a rule keeps answering only if its "
        "Wilson lower bound is at least 95% on dev and on test.",
        "",
    ]
    t_lines, t_low = rule_section("Test split (benchmarks/ci/test)", test)
    d_lines, d_low = rule_section("Dev split (benchmarks/ci/dev)", dev)
    out += [*t_lines, "", *d_lines, "", "### Stop rule", ""]
    keep = []
    for rule in sorted(set(t_low) | set(d_low)):
        lo_t, lo_d = t_low.get(rule), d_low.get(rule)
        stays = lo_t is not None and lo_d is not None and min(lo_t, lo_d) >= STOP_LOWER
        keep += [rule] if stays else []
        fmt = lambda x: f"{x:.0%}" if x is not None else "no answers"  # noqa: E731
        out.append(
            f"- {rule}: Wilson lower {fmt(lo_d)} dev, {fmt(lo_t)} test: "
            + ("stays." if stays else "abstain.")
        )
    out.append(
        "- For scale: a rule right on every one of n cases has Wilson lower >= 95% only from "
        f"n = {next(n for n in range(1, 1000) if wilson(n, n)[0] >= STOP_LOWER)}."
    )

    lad = await load_ladder(labels)
    now = await load_ladder(labels, STATES)

    def as_set(_lad: Ladder, case: str, rep: int) -> Outcome_:
        """The ladder as the code runs it, rules gated by triage.STATES (added 2026-12-09)."""
        s = climb(case, rep, None, now.rules[case], now.cheap[case, rep], now.strong[case, rep])
        return s.passed, s.cost

    wrong_cases = {c for c in lad.rules if lad.rules[c].answered and not lad.rules[c].passed}
    arms: dict[str, Policy] = {
        "strong model alone (Opus)": strong_only,
        "ladder as published": current,
        "rules abstain on their wrong cases": rules_abstain_on(lambda _l, c: c in wrong_cases),
        "rules perfect where they answer": perfect_rules,
        "rules abstain on matrix_minority": rules_abstain_on(
            lambda _l, c: _l.rule[c] == "matrix_minority"
        ),
        "rules abstain unless they pass the stop rule": rules_abstain_on(
            lambda _l, c: _l.rule[c] not in keep
        ),
        "ladder as the code runs it (triage.STATES)": as_set,
        "cheap model checks every rule answer, disagreement to strong": cheap_checks_rules,
        "escalate nothing": escalate_with(None),
        "escalate on no answer only": escalate_with(frozenset()),
        "escalate on any lint flag": escalate_with(
            frozenset(f for a in lad.cheap.values() for f in a.flags)
        ),
    }
    # Anchors: today's rules must match the published rules rows, and the replayed ladder
    # must match the published ladder.jsonl run for run, or the numbers above describe
    # something other than the published sweep.
    published_rules = {
        r["scenario_id"]: r["grade"]["passed"]
        for r in map(json.loads, (SWEEP / "rows.jsonl").read_text().splitlines())
        if r["config"] == "rules"
    }
    drift = [c.case for c in test if published_rules.get(c.case) != c.passed]
    shipped = [json.loads(x) for x in (SWEEP / "readings" / "ladder.jsonl").read_text().split()]
    mine = [current(lad, c, r) for c, r in lad.keys]
    ladder_drift = sum(
        1 for s, (ok, cost) in zip(shipped, mine, strict=True)
        if s["passed"] != ok or abs(s["cost"] - cost) > 1e-9
    )  # fmt: skip
    out += [
        "",
        f"Anchors: rule passes differing from the published `rules` rows: {len(drift)}"
        + (f" ({', '.join(drift)})" if drift else "")
        + f"; replayed ladder runs differing from readings/ladder.jsonl: {ladder_drift} "
        f"of {len(shipped)}.",
    ]
    t = {name: tallies(lad, p) for name, p in arms.items()}
    base, pub = t["strong model alone (Opus)"], t["ladder as published"]
    ladder_wrong = [(c, r) for c, r in lad.keys if not current(lad, c, r)[0]]
    from_rules = [(c, r) for c, r in ladder_wrong if c in wrong_cases]
    out += [
        "",
        "## Ladder attribution (replayed from ci-test-2026-11-23, cost estimated)",
        "",
        f"The ladder replay has {len(lad.keys)} runs and {len(ladder_wrong)} wrong; "
        f"{len(from_rules)} of them are the {len(wrong_cases)} cases the rules got wrong "
        f"(x3 repeats). On those runs Opus passed "
        f"{sum(lad.strong[k].passed for k in lad.keys if k[0] in wrong_cases)} of "
        f"{sum(1 for k in lad.keys if k[0] in wrong_cases)} and Haiku "
        f"{sum(lad.cheap[k].passed for k in lad.keys if k[0] in wrong_cases)}.",
        "",
        "Gaps are arm minus the named reference, in points, with a repository bootstrap "
        "interval (same draw for both sides).",
        "",
        "| arm | balanced accuracy | pooled | spend | cost per solved | balanced vs Opus "
        "| balanced vs published ladder |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, ts in t.items():
        v = list(ts.values())
        out.append(
            f"| {name} | {balanced(v):.1%} | {pooled(v):.1%} | ${sum(x.cost for x in v):.2f} "
            f"| ${cost_per_solved(v):.4f} | {pts(paired(ts, base, balanced))} "
            f"| {pts(paired(ts, pub, balanced))} |"
        )
    lift = paired(t["ladder as published"], t["escalate nothing"], balanced)
    out += [
        "",
        f"Lint lift (published escalation minus escalate nothing, balanced accuracy): "
        f"{pts(lift)} points. "
        + (
            "The interval includes 0: the escalation is not shown to help."
            if lift[1] <= 0 <= lift[2]
            else "The interval excludes 0."
        ),
        "Note: the published escalation already sends every no-answer cheap run up; "
        "'escalate on no answer only' isolates the change_without_commit lint.",
        f"Lint alone over no-answer only: "
        f"{pts(paired(t['ladder as published'], t['escalate on no answer only'], balanced))}.",
    ]
    print("\n".join(out))


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
