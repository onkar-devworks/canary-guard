import json
import math
from dataclasses import replace

import pytest

from canary_guard.sources import FileSource, PrometheusSource, SourceError

from .fake_prometheus import fake_prometheus, series


def with_url(cfg, url, **kw):
    return replace(cfg, prometheus=replace(cfg.prometheus, url=url, **kw))


def test_prometheus_fetch_renders_selector_and_window(cfg):
    def responder(query):
        return 200, series([1.0, 2.0, float("nan"), 3.0])

    with fake_prometheus(responder) as (url, seen):
        src = PrometheusSource(with_url(cfg, url), now=10_000)
        values = src.fetch(cfg.metrics[0], "canary")

    assert values == [1.0, 2.0, 3.0]  # NaN dropped
    req = seen[0]
    assert req["path"] == "/api/v1/query_range"
    assert 'track="canary"' in req["params"]["query"]
    assert float(req["params"]["end"]) - float(req["params"]["start"]) == 600
    assert req["params"]["step"] == "30s"


def test_empty_result_returns_no_samples(cfg):
    empty = {"status": "success", "data": {"resultType": "matrix", "result": []}}
    with fake_prometheus(lambda q: (200, empty)) as (url, _):
        assert PrometheusSource(with_url(cfg, url)).fetch(cfg.metrics[0], "baseline") == []


def test_multiple_series_is_an_error(cfg):
    body = series([1.0])
    body["data"]["result"] *= 2
    with (
        fake_prometheus(lambda q: (200, body)) as (url, _),
        pytest.raises(SourceError, match="single series"),
    ):
        PrometheusSource(with_url(cfg, url)).fetch(cfg.metrics[0], "canary")


def test_http_and_query_errors(cfg):
    with (
        fake_prometheus(lambda q: (400, {"status": "error", "error": "parse error"})) as (
            url,
            _,
        ),
        pytest.raises(SourceError, match="HTTP 400"),
    ):
        PrometheusSource(with_url(cfg, url)).fetch(cfg.metrics[0], "canary")

    with (
        fake_prometheus(lambda q: (200, {"status": "error", "error": "bad"})) as (
            url,
            _,
        ),
        pytest.raises(SourceError, match="bad"),
    ):
        PrometheusSource(with_url(cfg, url)).fetch(cfg.metrics[0], "canary")


def test_unreachable_prometheus(cfg):
    src = PrometheusSource(with_url(cfg, "http://127.0.0.1:9", timeout_seconds=1))
    with pytest.raises(SourceError):
        src.fetch(cfg.metrics[0], "canary")


def test_bearer_token(cfg, monkeypatch):
    with fake_prometheus(lambda q: (200, series([1.0]))) as (url, seen):
        c = with_url(cfg, url, bearer_token_env="PROM_TOKEN")
        with pytest.raises(SourceError, match="PROM_TOKEN"):
            PrometheusSource(c).fetch(cfg.metrics[0], "canary")
        monkeypatch.setenv("PROM_TOKEN", "s3cret")
        PrometheusSource(c).fetch(cfg.metrics[0], "canary")
    assert seen[-1]["headers"]["Authorization"] == "Bearer s3cret"


def test_file_source(cfg, tmp_path):
    p = tmp_path / "s.json"
    p.write_text(json.dumps({"canary": {"error-rate": [0.1, "NaN", 0.2]}}))
    src = FileSource(p)
    assert src.fetch(cfg.metrics[0], "canary") == [0.1, 0.2]
    assert src.fetch(cfg.metrics[0], "baseline") == []
    assert not any(math.isnan(v) for v in src.fetch(cfg.metrics[0], "canary"))


def test_file_source_errors(tmp_path):
    with pytest.raises(SourceError):
        FileSource(tmp_path / "missing.json")
