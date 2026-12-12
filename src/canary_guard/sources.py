"""Metric sources: a live Prometheus server, or a JSON file for offline runs."""

from __future__ import annotations

import json
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Protocol

from .config import Config, MetricConfig


class SourceError(RuntimeError):
    """Raised when metric data cannot be fetched."""


class Source(Protocol):
    def fetch(self, metric: MetricConfig, group: str) -> list[float]:
        """Return the samples for ``metric`` in ``group`` ('canary' or 'baseline')."""
        ...


def _finite(values: list[float]) -> list[float]:
    return [v for v in values if math.isfinite(v)]


class PrometheusSource:
    """Fetches samples with the Prometheus HTTP API ``/api/v1/query_range``."""

    def __init__(self, cfg: Config, now: float | None = None) -> None:
        self.cfg = cfg
        self.end = now if now is not None else time.time()
        self.start = self.end - cfg.analysis.lookback_seconds

    def _selector(self, group: str) -> str:
        return self.cfg.canary_selector if group == "canary" else self.cfg.baseline_selector

    def query_url(self, metric: MetricConfig, group: str) -> str:
        params = {
            "query": metric.render(self._selector(group)),
            "start": f"{self.start:.3f}",
            "end": f"{self.end:.3f}",
            "step": f"{self.cfg.analysis.step_seconds}s",
        }
        return f"{self.cfg.prometheus.url}/api/v1/query_range?{urllib.parse.urlencode(params)}"

    def fetch(self, metric: MetricConfig, group: str) -> list[float]:
        req = urllib.request.Request(self.query_url(metric, group))
        token_env = self.cfg.prometheus.bearer_token_env
        if token_env:
            token = os.environ.get(token_env)
            if not token:
                raise SourceError(f"environment variable {token_env} is not set")
            req.add_header("Authorization", f"Bearer {token}")
        try:
            with urllib.request.urlopen(req, timeout=self.cfg.prometheus.timeout_seconds) as res:
                body = json.load(res)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise SourceError(f"{metric.name}/{group}: HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise SourceError(f"{metric.name}/{group}: {exc}") from exc

        if body.get("status") != "success":
            raise SourceError(f"{metric.name}/{group}: {body.get('error', 'query failed')}")
        result = body.get("data", {}).get("result", [])
        if len(result) > 1:
            raise SourceError(
                f"{metric.name}/{group}: query returned {len(result)} series; "
                "aggregate it to a single series (e.g. wrap in sum(...))"
            )
        if not result:
            return []
        return _finite([float(v) for _, v in result[0].get("values", [])])


class FileSource:
    """Reads samples from JSON: ``{"canary": {"<metric>": [..]}, "baseline": {...}}``."""

    def __init__(self, path: str | Path) -> None:
        try:
            self.data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SourceError(f"cannot read samples file {path}: {exc}") from exc

    def fetch(self, metric: MetricConfig, group: str) -> list[float]:
        values = self.data.get(group, {}).get(metric.name, [])
        return _finite([float(v) for v in values])
