import math

import pytest

from canary_guard.analysis import (
    MetricResult,
    Status,
    Verdict,
    analyze,
    decide,
    judge_metric,
    relative_change,
)
from canary_guard.config import Direction, MetricConfig

from .conftest import noisy

LOWER = MetricConfig(name="m", query="x{$selector}", tolerance=0.10)
HIGHER = MetricConfig(
    name="t", query="x{$selector}", direction=Direction.HIGHER_IS_BETTER, tolerance=0.10
)


def judge(metric, canary, baseline):
    return judge_metric(metric, canary, baseline, min_samples=10, significance=0.05)


class DictSource:
    def __init__(self, data):
        self.data = data

    def fetch(self, metric, group):
        return self.data[group].get(metric.name, [])


def test_relative_change():
    assert relative_change(1.1, 1.0) == pytest.approx(0.1)
    assert relative_change(0, 0) == 0
    assert math.isinf(relative_change(1, 0))


def test_equal_distributions_pass():
    r = judge(LOWER, noisy(100, seed=1), noisy(100, seed=2))
    assert r.status is Status.PASS
    assert r.p_value is not None and r.p_value > 0.05


def test_significant_regression_fails():
    r = judge(LOWER, noisy(150, seed=1), noisy(100, seed=2))
    assert r.status is Status.FAIL
    assert "significantly worse" in r.reasons[0]


def test_significant_but_within_tolerance_passes():
    # 5% worse, statistically detectable but inside the 10% tolerance.
    r = judge(LOWER, noisy(105, spread=0.01, seed=1), noisy(100, spread=0.01, seed=2))
    assert r.p_value is not None and r.p_value < 0.05
    assert r.status is Status.PASS


def test_improvement_never_fails():
    r = judge(LOWER, noisy(50, seed=1), noisy(100, seed=2))
    assert r.status is Status.PASS


def test_higher_is_better_drop_fails():
    r = judge(HIGHER, noisy(60, seed=1), noisy(100, seed=2))
    assert r.status is Status.FAIL


def test_absolute_limit():
    m = MetricConfig(name="err", query="x{$selector}", absolute_limit=0.01, tolerance=10)
    r = judge(m, noisy(0.02, seed=1), noisy(0.02, seed=2))
    assert r.status is Status.FAIL
    assert "absolute limit" in r.reasons[0]
    hm = MetricConfig(
        name="ok",
        query="x{$selector}",
        direction=Direction.HIGHER_IS_BETTER,
        absolute_limit=0.99,
        tolerance=10,
    )
    assert judge(hm, noisy(0.95, 20, 0.001), noisy(0.95, 20, 0.001, 3)).status is Status.FAIL


def test_insufficient_data():
    r = judge(LOWER, [1.0] * 3, noisy(100))
    assert r.status is Status.NODATA


def _res(name, status, weight=1.0, critical=False):
    return MetricResult(name=name, status=status, weight=weight, critical=critical)


@pytest.mark.parametrize(
    "results,verdict",
    [
        ([_res("a", Status.PASS), _res("b", Status.PASS)], Verdict.PROMOTE),
        ([_res("a", Status.FAIL, critical=True), _res("b", Status.PASS, 10)], Verdict.ROLLBACK),
        ([_res("a", Status.PASS, 3), _res("b", Status.NODATA)], Verdict.INCONCLUSIVE),
        ([_res("a", Status.PASS, 4), _res("b", Status.FAIL)], Verdict.INCONCLUSIVE),  # 80
        ([_res("a", Status.PASS), _res("b", Status.FAIL)], Verdict.ROLLBACK),  # 50
    ],
)
def test_decide(results, verdict):
    assert decide(results, pass_score=90, marginal_score=75).verdict is verdict


def test_analyze_healthy_canary_promotes(cfg):
    data = {
        "canary": {
            "error-rate": noisy(0.01, seed=1),
            "p99-latency": noisy(0.25, seed=2),
            "throughput": noisy(50, seed=3),
        },
        "baseline": {
            "error-rate": noisy(0.01, seed=4),
            "p99-latency": noisy(0.25, seed=5),
            "throughput": noisy(50, seed=6),
        },
    }
    report = analyze(cfg, DictSource(data))
    assert report.verdict is Verdict.PROMOTE
    assert report.score == 100.0


def test_analyze_bad_canary_rolls_back(cfg):
    data = {
        "canary": {
            "error-rate": noisy(0.04, seed=1),
            "p99-latency": noisy(0.25, seed=2),
            "throughput": noisy(50, seed=3),
        },
        "baseline": {
            "error-rate": noisy(0.01, seed=4),
            "p99-latency": noisy(0.25, seed=5),
            "throughput": noisy(50, seed=6),
        },
    }
    report = analyze(cfg, DictSource(data))
    assert report.verdict is Verdict.ROLLBACK
    assert "error-rate" in report.summary
    assert report.to_dict()["verdict"] == "rollback"
