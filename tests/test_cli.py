import json

import pytest
import yaml

from canary_guard.cli import main

from .conftest import BASE_CONFIG, noisy
from .fake_prometheus import fake_prometheus, series


@pytest.fixture
def config_file(tmp_path):
    p = tmp_path / "canary.yaml"
    p.write_text(yaml.safe_dump(BASE_CONFIG))
    return p


def samples(tmp_path, canary_err: float):
    data = {
        "canary": {
            "error-rate": noisy(canary_err, seed=1),
            "p99-latency": noisy(0.2, seed=2),
            "throughput": noisy(40, seed=3),
        },
        "baseline": {
            "error-rate": noisy(0.01, seed=4),
            "p99-latency": noisy(0.2, seed=5),
            "throughput": noisy(40, seed=6),
        },
    }
    p = tmp_path / "samples.json"
    p.write_text(json.dumps(data))
    return p


def test_validate(config_file, capsys):
    assert main(["validate", "-c", str(config_file)]) == 0
    assert "OK: 3 metrics" in capsys.readouterr().out


def test_validate_bad_config(tmp_path, capsys):
    p = tmp_path / "bad.yaml"
    p.write_text("metrics: []")
    assert main(["validate", "-c", str(p)]) == 3
    assert "error:" in capsys.readouterr().err


def test_promote_exit_code_and_json(config_file, tmp_path, capsys):
    code = main(
        ["analyze", "-c", str(config_file), "--samples", str(samples(tmp_path, 0.01)), "-f", "json"]
    )
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["verdict"] == "promote"


def test_rollback_writes_outputs(config_file, tmp_path, monkeypatch, capsys):
    summary = tmp_path / "summary.md"
    gh_out = tmp_path / "gh_output"
    report = tmp_path / "report.txt"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("GITHUB_OUTPUT", str(gh_out))
    code = main(
        [
            "analyze",
            "-c",
            str(config_file),
            "--samples",
            str(samples(tmp_path, 0.05)),
            "-o",
            str(report),
        ]
    )
    assert code == 1
    assert "VERDICT: ROLLBACK" in capsys.readouterr().out
    assert "Canary analysis: **ROLLBACK**" in summary.read_text()
    assert "verdict=rollback" in gh_out.read_text()
    assert "error-rate" in report.read_text()


def test_markdown_format(config_file, tmp_path, capsys):
    main(
        [
            "analyze",
            "-c",
            str(config_file),
            "--samples",
            str(samples(tmp_path, 0.01)),
            "-f",
            "markdown",
        ]
    )
    assert "| Metric | Status |" in capsys.readouterr().out


def test_against_fake_prometheus_with_intervals(config_file, capsys):
    def responder(query):
        if "canary" in query and "errors_total" in query:
            return 200, series(noisy(0.03, seed=7))
        if "errors_total" in query:
            return 200, series(noisy(0.01, seed=8))
        return 200, series(noisy(1.0, seed=hash(query) % 100))

    with fake_prometheus(responder) as (url, seen):
        code = main(
            [
                "analyze",
                "-c",
                str(config_file),
                "--prometheus-url",
                url,
                "--intervals",
                "3",
                "--wait",
                "1s",
            ]
        )
    assert code == 1
    assert len(seen) == 6  # stopped after the first interval: 3 metrics x 2 groups
    assert "interval 1/3" in capsys.readouterr().err


def test_prometheus_unreachable_is_error(config_file, capsys):
    code = main(["analyze", "-c", str(config_file), "--prometheus-url", "http://127.0.0.1:9"])
    assert code == 3


def test_invalid_intervals(config_file):
    assert main(["analyze", "-c", str(config_file), "--intervals", "0"]) == 3
