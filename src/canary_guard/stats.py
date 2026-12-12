"""Small, dependency-free statistics used to compare canary and baseline.

The Mann-Whitney U test is non-parametric: it makes no normality assumption,
which suits latency and error-rate samples (skewed, heavy-tailed). This is the
same family of test used by Netflix/Google's Kayenta canary judge.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum


class Alternative(StrEnum):
    """Which direction counts as a significant difference."""

    GREATER = "greater"  # canary > baseline
    LESS = "less"  # canary < baseline
    TWO_SIDED = "two-sided"


@dataclass(frozen=True)
class MannWhitneyResult:
    u: float
    p_value: float
    #: Probability that a random canary sample exceeds a random baseline
    #: sample (common-language effect size). 0.5 means no difference.
    effect_size: float


def _ranks(values: Sequence[float]) -> tuple[list[float], float]:
    """Return average ranks (1-based) and the tie-correction term sum(t^3 - t)."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    tie_term = 0.0
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        t = j - i + 1
        tie_term += t**3 - t
        i = j + 1
    return ranks, tie_term


def _norm_sf(z: float) -> float:
    """Survival function (1 - CDF) of the standard normal distribution."""
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def mann_whitney_u(
    canary: Sequence[float],
    baseline: Sequence[float],
    alternative: Alternative = Alternative.TWO_SIDED,
) -> MannWhitneyResult:
    """Mann-Whitney U test with normal approximation, tie and continuity correction.

    Suitable for sample sizes of roughly 8+ per group, which is typical for
    canary windows sampled every 30-60 seconds.
    """
    n1, n2 = len(canary), len(baseline)
    if n1 == 0 or n2 == 0:
        raise ValueError("both samples must be non-empty")

    ranks, tie_term = _ranks(list(canary) + list(baseline))
    r1 = sum(ranks[:n1])
    u1 = r1 - n1 * (n1 + 1) / 2.0
    mean_u = n1 * n2 / 2.0
    n = n1 + n2
    var_u = n1 * n2 / 12.0 * ((n + 1) - tie_term / (n * (n - 1))) if n > 1 else 0.0
    effect = u1 / (n1 * n2)

    if var_u <= 0:  # all values identical
        return MannWhitneyResult(u=u1, p_value=1.0, effect_size=effect)

    sd = math.sqrt(var_u)
    if alternative is Alternative.GREATER:
        p = _norm_sf((u1 - mean_u - 0.5) / sd)
    elif alternative is Alternative.LESS:
        p = _norm_sf((mean_u - u1 - 0.5) / sd)
    else:
        z = (abs(u1 - mean_u) - 0.5) / sd
        p = min(1.0, 2.0 * _norm_sf(z))
    return MannWhitneyResult(u=u1, p_value=max(0.0, min(1.0, p)), effect_size=effect)


def mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else math.nan
