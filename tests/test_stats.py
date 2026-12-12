import math

import pytest

from canary_guard.stats import Alternative, _ranks, mann_whitney_u, mean


def test_ranks_with_ties():
    ranks, tie = _ranks([10, 20, 20, 30])
    assert ranks == [1.0, 2.5, 2.5, 4.0]
    assert tie == 6  # one tie group of size 2: 2^3 - 2


def test_identical_samples_are_not_significant():
    r = mann_whitney_u([1.0] * 10, [1.0] * 10, Alternative.GREATER)
    assert r.p_value == 1.0
    assert r.effect_size == pytest.approx(0.5)


def test_clearly_greater_sample_is_significant():
    canary = [float(x) for x in range(20, 40)]
    baseline = [float(x) for x in range(0, 20)]
    greater = mann_whitney_u(canary, baseline, Alternative.GREATER)
    less = mann_whitney_u(canary, baseline, Alternative.LESS)
    assert greater.p_value < 1e-6
    assert less.p_value > 0.99
    assert greater.effect_size == pytest.approx(1.0)


# Reference p-values computed with scipy.stats.mannwhitneyu(x, y, alternative=...,
# method="asymptotic", use_continuity=True). The second data set contains ties.
SMALL = ([1.1, 2.2, 3.3, 4.4, 5.5], [3.9, 5.1, 6.2, 7.3, 8.4])
# fmt: off
TIED = (
    [7.6, 7.7, 11.3, 5.4, 9.7, 5.5, 12.2, 10.4, 12.7, 9.0, 10.8, 9.4, 8.5,
     10.3, 7.5, 9.3, 11.4, 10.1, 9.2, 14.4, 10.1, 8.8, 10.3, 9.0, 9.2],
    [10.3, 15.1, 11.0, 11.4, 12.3, 15.0, 10.6, 9.8, 15.9, 8.1, 10.3, 12.3, 15.6,
     9.1, 6.1, 12.3, 10.0, 10.2, 11.9, 11.4, 11.6, 10.1, 13.6, 14.0, 11.1, 10.1,
     12.5, 12.0, 8.9, 10.1],
)
# fmt: on


@pytest.mark.parametrize(
    "data,u,expected",
    [
        (SMALL, 3.0, {"two-sided": 0.0601028059, "greater": 0.9816430718, "less": 0.0300514030}),
        (TIED, 196.0, {"two-sided": 0.0025329265, "greater": 0.9988024765, "less": 0.0012664632}),
    ],
)
def test_matches_scipy(data, u, expected):
    for alt, p in expected.items():
        r = mann_whitney_u(*data, Alternative(alt))
        assert r.u == u
        assert r.p_value == pytest.approx(p, rel=1e-6)


def test_empty_sample_raises():
    with pytest.raises(ValueError):
        mann_whitney_u([], [1.0])


def test_mean():
    assert mean([1, 2, 3]) == 2
    assert math.isnan(mean([]))
