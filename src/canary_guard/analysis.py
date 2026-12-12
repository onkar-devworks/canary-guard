"""Canary judge: compares canary and baseline metrics and produces a verdict."""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from enum import StrEnum
from typing import Any

from .config import Config, Direction, MetricConfig
from .sources import Source
from .stats import Alternative, mann_whitney_u, mean


class Status(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    NODATA = "nodata"


class Verdict(StrEnum):
    PROMOTE = "promote"
    ROLLBACK = "rollback"
    INCONCLUSIVE = "inconclusive"

    @property
    def exit_code(self) -> int:
        return {Verdict.PROMOTE: 0, Verdict.ROLLBACK: 1, Verdict.INCONCLUSIVE: 2}[self]


@dataclass
class MetricResult:
    name: str
    status: Status
    weight: float
    critical: bool
    canary_mean: float | None = None
    baseline_mean: float | None = None
    relative_change: float | None = None
    p_value: float | None = None
    canary_samples: int = 0
    baseline_samples: int = 0
    reasons: list[str] = field(default_factory=list)


@dataclass
class Report:
    verdict: Verdict
    score: float
    metrics: list[MetricResult]
    summary: str

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["verdict"] = self.verdict.value
        for m in d["metrics"]:
            m["status"] = m["status"].value
        return d


def relative_change(canary: float, baseline: float) -> float:
    """(canary - baseline) / |baseline|, with sensible handling of a zero baseline."""
    if baseline == 0:
        if canary == 0:
            return 0.0
        return math.copysign(math.inf, canary)
    return (canary - baseline) / abs(baseline)


def judge_metric(
    metric: MetricConfig,
    canary: list[float],
    baseline: list[float],
    *,
    min_samples: int,
    significance: float,
) -> MetricResult:
    res = MetricResult(
        name=metric.name,
        status=Status.PASS,
        weight=metric.weight,
        critical=metric.critical,
        canary_samples=len(canary),
        baseline_samples=len(baseline),
    )
    if len(canary) < min_samples or len(baseline) < min_samples:
        res.status = Status.NODATA
        res.reasons.append(
            f"not enough samples (canary={len(canary)}, baseline={len(baseline)}, "
            f"need {min_samples})"
        )
        return res

    c_mean, b_mean = mean(canary), mean(baseline)
    res.canary_mean, res.baseline_mean = c_mean, b_mean
    lower_better = metric.direction is Direction.LOWER_IS_BETTER
    alt = Alternative.GREATER if lower_better else Alternative.LESS
    mw = mann_whitney_u(canary, baseline, alt)
    res.p_value = mw.p_value

    rel = relative_change(c_mean, b_mean)
    res.relative_change = rel
    # Positive degradation always means "canary is worse".
    degradation = rel if lower_better else -rel

    if mw.p_value < significance and degradation > metric.tolerance:
        res.status = Status.FAIL
        res.reasons.append(
            f"canary significantly worse (p={mw.p_value:.4f}) and "
            f"{_pct(degradation)} worse than baseline (tolerance {_pct(metric.tolerance)})"
        )

    if metric.absolute_limit is not None:
        breached = (
            c_mean > metric.absolute_limit if lower_better else c_mean < metric.absolute_limit
        )
        if breached:
            res.status = Status.FAIL
            bound = "above" if lower_better else "below"
            res.reasons.append(
                f"canary mean {c_mean:.6g} is {bound} the absolute limit {metric.absolute_limit:g}"
            )
    return res


def _pct(x: float) -> str:
    return "inf%" if math.isinf(x) else f"{x * 100:.1f}%"


def decide(results: list[MetricResult], pass_score: float, marginal_score: float) -> Report:
    total = sum(r.weight for r in results)
    passed = sum(r.weight for r in results if r.status is Status.PASS)
    score = round(100.0 * passed / total, 1) if total else 0.0

    critical_fail = [r.name for r in results if r.critical and r.status is Status.FAIL]
    nodata = [r.name for r in results if r.status is Status.NODATA]
    failed = [r.name for r in results if r.status is Status.FAIL]

    if critical_fail:
        verdict = Verdict.ROLLBACK
        summary = f"critical metric failed: {', '.join(critical_fail)}"
    elif score >= pass_score:
        verdict = Verdict.PROMOTE
        summary = f"score {score} >= {pass_score}"
    elif nodata:
        verdict = Verdict.INCONCLUSIVE
        summary = f"score {score} with missing data for: {', '.join(nodata)}"
    elif score >= marginal_score:
        verdict = Verdict.INCONCLUSIVE
        summary = f"marginal score {score} (promote at {pass_score}); failed: {', '.join(failed)}"
    else:
        verdict = Verdict.ROLLBACK
        summary = f"score {score} < {marginal_score}; failed: {', '.join(failed)}"
    return Report(verdict=verdict, score=score, metrics=results, summary=summary)


def analyze(cfg: Config, source: Source) -> Report:
    a = cfg.analysis
    results = [
        judge_metric(
            m,
            source.fetch(m, "canary"),
            source.fetch(m, "baseline"),
            min_samples=a.min_samples,
            significance=a.significance,
        )
        for m in cfg.metrics
    ]
    return decide(results, a.pass_score, a.marginal_score)
