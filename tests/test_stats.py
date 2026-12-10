"""Interval and pass@k arithmetic, checked against hand-computed values."""

import pytest

from rootcause.application.stats import (
    cluster_bootstrap,
    mde80,
    pass_at_k,
    pass_hat_k,
    percentile,
    wilson,
)


def test_wilson_interval_matches_the_closed_form():
    lo, hi = wilson(18, 24)
    assert lo == pytest.approx(0.5509, abs=1e-3)
    assert hi == pytest.approx(0.8800, abs=1e-3)
    assert wilson(0, 24)[0] == 0.0
    assert wilson(24, 24)[1] == pytest.approx(1.0)
    assert wilson(0, 0) == (0.0, 1.0)


def test_cluster_bootstrap_resamples_whole_scenarios():
    # Two scenarios of three runs: a draw is (a, a) 3/3, (a, b) 4/6 or (b, b) 1/3.
    assert cluster_bootstrap([[True] * 3, [True, False, False]]) == (1 / 3, 1.0)
    # Repeats that always agree give no extra information: same interval at 1 run or 30.
    one = [[True], [False], [True], [True]]
    assert cluster_bootstrap(one) == cluster_bootstrap([c * 30 for c in one])
    # All passing: no resample can show a miss, so it falls back to Wilson over scenarios.
    assert cluster_bootstrap([[True] * 3] * 8) == wilson(8, 8)
    assert cluster_bootstrap([]) == cluster_bootstrap([[True, True]]) == (0.0, 1.0)


def test_pass_at_k_is_any_success_and_pass_hat_k_is_every_success():
    # 3 runs, 2 correct, k=2. Any correct: 1 - C(1,2)/C(3,2) = 1. All correct: C(2,2)/C(3,2).
    assert pass_at_k(n=3, c=2, k=2) == 1.0
    assert pass_hat_k(n=3, c=2, k=2) == pytest.approx(1 / 3)
    assert pass_at_k(n=3, c=0, k=1) == 0.0
    assert pass_hat_k(n=3, c=3, k=3) == 1.0
    with pytest.raises(ValueError):
        pass_hat_k(n=2, c=1, k=3)


def test_percentile_interpolates():
    assert percentile([1, 2, 3, 4], 50) == 2.5
    assert percentile([10], 90) == 10
    assert percentile([], 50) == 0.0


def test_mde80_projects_to_another_number_of_cases_at_the_same_spread():
    d = [0.0, 1.0, 0.0, -1.0, 0.0, 1.0, 0.0, 0.0, 1.0, 0.0]
    assert mde80(d, len(d)) == mde80(d)
    # Four times the cases at the same sd: about half the gap (t quantiles shrink a little too).
    assert 0.4 < mde80(d, 4 * len(d)) / mde80(d) < 0.5
