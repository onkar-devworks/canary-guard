"""Configuration model and loader for canary analysis."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from string import Template
from typing import Any

import yaml


class ConfigError(ValueError):
    """Raised when the configuration is invalid."""


class Direction(StrEnum):
    LOWER_IS_BETTER = "lower-is-better"  # error rate, latency
    HIGHER_IS_BETTER = "higher-is-better"  # throughput, success ratio


_DURATION_RE = re.compile(r"^(\d+)(s|m|h)$")
_UNITS = {"s": 1, "m": 60, "h": 3600}


def parse_duration(value: str | int | float) -> int:
    """Parse '30s', '10m', '1h' (or a number of seconds) into seconds."""
    if isinstance(value, bool):
        raise ConfigError(f"invalid duration: {value!r}")
    if isinstance(value, (int, float)):
        if value <= 0:
            raise ConfigError(f"duration must be positive: {value!r}")
        return int(value)
    m = _DURATION_RE.match(str(value).strip())
    if not m:
        raise ConfigError(f"invalid duration {value!r}; use e.g. 30s, 10m, 1h")
    seconds = int(m.group(1)) * _UNITS[m.group(2)]
    if seconds <= 0:
        raise ConfigError(f"duration must be positive: {value!r}")
    return seconds


@dataclass(frozen=True)
class MetricConfig:
    name: str
    query: str
    direction: Direction = Direction.LOWER_IS_BETTER
    #: Allowed relative degradation of the canary mean vs baseline (0.1 = 10%).
    tolerance: float = 0.10
    #: Hard limit on the canary mean, regardless of baseline (e.g. 0.01 error ratio).
    #: An upper bound for lower-is-better metrics, a lower bound otherwise.
    absolute_limit: float | None = None
    weight: float = 1.0
    #: A failing critical metric forces a rollback regardless of the score.
    critical: bool = False

    def render(self, selector: str) -> str:
        """Substitute ``$selector`` / ``${selector}`` in the PromQL template."""
        return Template(self.query).substitute(selector=selector)


@dataclass(frozen=True)
class AnalysisConfig:
    lookback_seconds: int = 600
    step_seconds: int = 30
    min_samples: int = 10
    significance: float = 0.05
    pass_score: float = 90.0
    marginal_score: float = 75.0


@dataclass(frozen=True)
class PrometheusConfig:
    url: str = "http://localhost:9090"
    timeout_seconds: float = 10.0
    #: Name of an environment variable holding a bearer token (never the token itself).
    bearer_token_env: str | None = None


@dataclass(frozen=True)
class Config:
    canary_selector: str
    baseline_selector: str
    metrics: tuple[MetricConfig, ...]
    analysis: AnalysisConfig = field(default_factory=AnalysisConfig)
    prometheus: PrometheusConfig = field(default_factory=PrometheusConfig)


def _require(d: dict[str, Any], key: str, ctx: str) -> Any:
    if key not in d or d[key] in (None, ""):
        raise ConfigError(f"{ctx}: missing required key '{key}'")
    return d[key]


def _metric(raw: Any, idx: int) -> MetricConfig:
    ctx = f"metrics[{idx}]"
    if not isinstance(raw, dict):
        raise ConfigError(f"{ctx}: must be a mapping")
    name = str(_require(raw, "name", ctx))
    query = str(_require(raw, "query", ctx))
    if "$selector" not in query and "${selector}" not in query:
        raise ConfigError(f"{ctx} ({name}): query must contain $selector or ${{selector}}")
    try:
        direction = Direction(raw.get("direction", Direction.LOWER_IS_BETTER.value))
    except ValueError as exc:
        raise ConfigError(
            f"{ctx} ({name}): direction must be 'lower-is-better' or 'higher-is-better'"
        ) from exc
    tolerance = float(raw.get("tolerance", 0.10))
    weight = float(raw.get("weight", 1.0))
    if tolerance < 0:
        raise ConfigError(f"{ctx} ({name}): tolerance must be >= 0")
    if weight <= 0:
        raise ConfigError(f"{ctx} ({name}): weight must be > 0")
    limit = raw.get("absolute_limit")
    return MetricConfig(
        name=name,
        query=query,
        direction=direction,
        tolerance=tolerance,
        absolute_limit=None if limit is None else float(limit),
        weight=weight,
        critical=bool(raw.get("critical", False)),
    )


def from_dict(raw: Any) -> Config:
    if not isinstance(raw, dict):
        raise ConfigError("config root must be a mapping")

    canary = _require(raw, "canary", "config")
    baseline = _require(raw, "baseline", "config")
    canary_sel = str(_require(canary, "selector", "canary"))
    baseline_sel = str(_require(baseline, "selector", "baseline"))
    if canary_sel == baseline_sel:
        raise ConfigError("canary and baseline selectors must differ")

    metrics_raw = _require(raw, "metrics", "config")
    if not isinstance(metrics_raw, list) or not metrics_raw:
        raise ConfigError("config: 'metrics' must be a non-empty list")
    metrics = tuple(_metric(m, i) for i, m in enumerate(metrics_raw))
    names = [m.name for m in metrics]
    if len(set(names)) != len(names):
        raise ConfigError("config: metric names must be unique")

    a = raw.get("analysis") or {}
    analysis = AnalysisConfig(
        lookback_seconds=parse_duration(a.get("lookback", "10m")),
        step_seconds=parse_duration(a.get("step", "30s")),
        min_samples=int(a.get("min_samples", 10)),
        significance=float(a.get("significance", 0.05)),
        pass_score=float(a.get("pass_score", 90)),
        marginal_score=float(a.get("marginal_score", 75)),
    )
    if not 0 < analysis.significance < 1:
        raise ConfigError("analysis.significance must be between 0 and 1")
    if not 0 <= analysis.marginal_score <= analysis.pass_score <= 100:
        raise ConfigError("analysis: require 0 <= marginal_score <= pass_score <= 100")
    if analysis.min_samples < 3:
        raise ConfigError("analysis.min_samples must be >= 3")

    p = raw.get("prometheus") or {}
    prom = PrometheusConfig(
        url=str(p.get("url", "http://localhost:9090")).rstrip("/"),
        timeout_seconds=float(p.get("timeout_seconds", 10)),
        bearer_token_env=p.get("bearer_token_env"),
    )
    return Config(canary_sel, baseline_sel, metrics, analysis, prom)


def load(path: str | Path) -> Config:
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"cannot read config {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"invalid YAML in {path}: {exc}") from exc
    return from_dict(raw)
