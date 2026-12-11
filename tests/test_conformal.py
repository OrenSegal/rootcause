"""Learn then Test calibration (application/conformal.py): the guarantee holds on synthetic
data, too few points abstain everywhere, and the ladder escalates under the certified threshold."""

import random
from math import inf, sqrt
from pathlib import Path

from test_ladder import att, runner, sweep  # noqa: F401  (sweep is a fixture)

from rootcause.application.conformal import (
    CHEAP,
    GRID,
    accept_at,
    binomial_p,
    calibrate,
    certify,
    read,
    states,
)
from rootcause.application.ladder import BELOW_THRESHOLD, climb
from rootcause.interfaces.cli import app


def test_binomial_p_is_the_exact_tail_not_wilson():
    # Wilson at one-sided z = 1.645 would certify 52 of 52 at 95%; the exact tail does not.
    assert abs(binomial_p(0, 52, 0.05) - 0.95**52) < 1e-12
    assert certify("r", [("c", 1.0, True)] * 52, 0.05, 0.05).threshold is None
    assert certify("r", [("c", 1.0, True)] * 59, 0.05, 0.05).threshold == 1.0
    assert binomial_p(0, 0, 0.05) == 1.0  # no points, no evidence


def test_the_guarantee_holds_when_precision_is_just_below_the_bar():
    """True precision 0.89 at every threshold, bar 0.90: every null is true, so a certified
    threshold is a family-wise error, which must happen at most delta of the time."""
    alpha, delta, sims = 0.10, 0.10, 2000
    rng = random.Random(0)
    wrong = 0
    for _ in range(sims):
        points = [(f"c{i}", rng.random(), rng.random() < 0.89) for i in range(300)]
        wrong += certify(CHEAP, points, alpha, delta, GRID).threshold is not None
    assert wrong / sims <= delta + 3 * sqrt(delta * (1 - delta) / sims)


def test_a_precise_answerer_is_certified_and_its_precision_holds():
    """Precision rises with confidence: 0.99 above 0.5, 0.3 below, so the true precision of
    answers at or above a threshold clears 0.90 only from about 0.43 up. The calibrated
    threshold must keep only answers whose precision clears the bar on fresh data."""
    alpha, delta = 0.10, 0.10
    rng = random.Random(1)

    def draw(n: int) -> list[tuple[str, float, bool]]:
        out = []
        for i in range(n):
            s = rng.random()
            out.append((f"c{i}", s, rng.random() < (0.99 if s >= 0.5 else 0.3)))
        return out

    cal = certify(CHEAP, draw(400), alpha, delta, GRID)
    assert cal.threshold is not None and cal.threshold >= 0.43
    fresh = read(cal, draw(4000))
    assert fresh.precision is not None and fresh.precision >= 1 - alpha
    assert fresh.verdict == "held"


def test_fixed_sequence_stops_at_the_first_failure():
    # Errors among the most confident answers: 1.00 fails, so nothing lower is tested.
    points = [("a", 1.0, False)] * 3 + [("b", 0.5, True)] * 200
    cal = certify(CHEAP, points, 0.10, 0.10, GRID)
    assert cal.threshold is None and len(cal.levels) == 1


def test_a_threshold_no_point_reaches_is_skipped_not_failed():
    # No answer states 1.00 or 0.95; the walk starts at 0.90, the highest populated level, and
    # goes down to 0.65, the lowest level that still keeps only the 0.9 answers.
    points = [("a", 0.9, True)] * 50 + [("b", 0.6, False)] * 50
    cal = certify(CHEAP, points, 0.10, 0.10, GRID)
    assert cal.threshold == 0.65
    assert [(lv.threshold, lv.n) for lv in cal.levels[:3]] == [(1.0, 0), (0.95, 0), (0.9, 50)]
    assert certify("r", [], 0.10, 0.10).threshold is None  # a rule that never fired abstains


def test_too_few_calibration_points_abstain_everywhere():
    """51 cases, all correct, as on dev: at alpha 0.05 and delta 0.05 split five ways, no
    component can be certified, so every case goes to the strong model."""
    rules = [(f"c{i}", "one_commit_named", True) for i in range(51)]
    cheap = [(f"c{i}", 1.0, True) for i in range(51)]
    cals = calibrate(rules, cheap, alpha=0.05, delta=0.05)
    assert all(c.threshold is None for c in cals)
    assert set(states(cals).values()) == {"abstains"}
    assert accept_at(cals) == inf
    assert {c.delta for c in cals} == {0.01}
    vacuous = read(cals[-1], cheap)
    assert (vacuous.answered, vacuous.verdict) == (0, "vacuous")


def test_the_ladder_escalates_a_cheap_answer_under_the_certified_threshold():
    abstain, strong = att(False, 0.0, answered=False), att(True, 5.0)
    sure = att(True, 1.0).model_copy(update={"confidence": 0.95})
    unsure = att(True, 1.0).model_copy(update={"confidence": 0.6})
    assert climb("a", 0, "change", abstain, unsure, strong).rung == "cheap"  # default: no bar
    assert climb("a", 0, "change", abstain, sure, strong, 0.9).rung == "cheap"
    up = climb("a", 0, "change", abstain, unsure, strong, 0.9)
    assert (up.rung, up.cost, up.triggers) == ("strong", 6.0, [BELOW_THRESHOLD])
    assert climb("a", 0, "change", abstain, sure, strong, inf).rung == "strong"


def test_calibrate_command_reports_and_replays(sweep: Path):  # noqa: F811
    before = (sweep / "runs.sqlite").read_bytes()
    args = ["calibrate", str(sweep), "--cheap", "cheap", "--strong", "strong"]
    result = runner.invoke(app, [*args, "--evaluate", str(sweep)])
    assert result.exit_code == 0, result.output
    assert "| cheap | abstains | 0.0100 |" in result.output
    assert "no confidence threshold is certified" in result.output
    assert "rules answered 0, cheap kept 0, escalated to strong 2" in result.output
    assert (sweep / "runs.sqlite").read_bytes() == before  # read-only
