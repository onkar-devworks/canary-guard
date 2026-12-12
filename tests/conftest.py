from __future__ import annotations

import random

import pytest

from canary_guard.config import from_dict

BASE_CONFIG = {
    "canary": {"selector": 'job="app",track="canary"'},
    "baseline": {"selector": 'job="app",track="stable"'},
    "analysis": {"lookback": "10m", "step": "30s", "min_samples": 10},
    "metrics": [
        {
            "name": "error-rate",
            "query": (
                "sum(rate(errors_total{$selector}[1m])) / sum(rate(requests_total{$selector}[1m]))"
            ),
            "direction": "lower-is-better",
            "tolerance": 0.10,
            "absolute_limit": 0.05,
            "weight": 3,
            "critical": True,
        },
        {
            "name": "p99-latency",
            "query": (
                "histogram_quantile(0.99, sum by (le) (rate(latency_bucket{${selector}}[1m])))"
            ),
            "tolerance": 0.20,
            "weight": 2,
        },
        {
            "name": "throughput",
            "query": "sum(rate(requests_total{$selector}[1m]))",
            "direction": "higher-is-better",
            "tolerance": 0.25,
            "weight": 1,
        },
    ],
}


@pytest.fixture
def cfg_dict() -> dict:
    import copy

    return copy.deepcopy(BASE_CONFIG)


@pytest.fixture
def cfg(cfg_dict):
    return from_dict(cfg_dict)


def noisy(center: float, n: int = 20, spread: float = 0.05, seed: int = 1) -> list[float]:
    rnd = random.Random(seed)
    return [center * (1 + rnd.uniform(-spread, spread)) for _ in range(n)]
