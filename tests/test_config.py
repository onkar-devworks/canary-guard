import pytest

from canary_guard.config import ConfigError, Direction, from_dict, load, parse_duration


def test_valid_config(cfg):
    assert len(cfg.metrics) == 3
    assert cfg.analysis.lookback_seconds == 600
    assert cfg.metrics[2].direction is Direction.HIGHER_IS_BETTER
    assert cfg.metrics[0].critical


def test_render_selector(cfg):
    q = cfg.metrics[1].render('track="canary"')
    assert 'latency_bucket{track="canary"}' in q


@pytest.mark.parametrize("value,expected", [("30s", 30), ("10m", 600), ("1h", 3600), (45, 45)])
def test_parse_duration(value, expected):
    assert parse_duration(value) == expected


@pytest.mark.parametrize("value", ["10", "5d", "", "0s", -1, True])
def test_parse_duration_invalid(value):
    with pytest.raises(ConfigError):
        parse_duration(value)


@pytest.mark.parametrize(
    "mutate,message",
    [
        (lambda d: d.pop("canary"), "canary"),
        (lambda d: d["baseline"].update(selector=d["canary"]["selector"]), "must differ"),
        (lambda d: d.update(metrics=[]), "non-empty"),
        (lambda d: d["metrics"][0].update(query="up"), "selector"),
        (lambda d: d["metrics"][0].update(direction="sideways"), "direction"),
        (lambda d: d["metrics"][0].update(weight=0), "weight"),
        (lambda d: d["metrics"][0].update(tolerance=-1), "tolerance"),
        (lambda d: d["metrics"][1].update(name="error-rate"), "unique"),
        (lambda d: d["analysis"].update(significance=1.5), "significance"),
        (lambda d: d["analysis"].update(pass_score=50, marginal_score=80), "marginal_score"),
        (lambda d: d["analysis"].update(min_samples=1), "min_samples"),
        (lambda d: d["metrics"].append("nope"), "mapping"),
    ],
)
def test_invalid_configs(cfg_dict, mutate, message):
    mutate(cfg_dict)
    with pytest.raises(ConfigError, match=message):
        from_dict(cfg_dict)


def test_root_must_be_mapping():
    with pytest.raises(ConfigError):
        from_dict(["not", "a", "mapping"])


def test_load_errors(tmp_path):
    with pytest.raises(ConfigError, match="cannot read"):
        load(tmp_path / "missing.yaml")
    bad = tmp_path / "bad.yaml"
    bad.write_text("canary: [unclosed")
    with pytest.raises(ConfigError, match="invalid YAML"):
        load(bad)
