"""Command-line interface.

Exit codes: 0 promote, 1 rollback, 2 inconclusive, 3 configuration/data error.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from collections.abc import Sequence
from dataclasses import replace

from . import __version__
from .analysis import Report, Verdict, analyze
from .config import Config, ConfigError, load, parse_duration
from .report import RENDERERS, render_markdown
from .sources import FileSource, PrometheusSource, Source, SourceError

EXIT_ERROR = 3


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="canary-guard",
        description="Automated canary analysis: compare canary vs baseline metrics "
        "from Prometheus and decide to promote or roll back.",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    a = sub.add_parser("analyze", help="run the analysis and print a verdict")
    a.add_argument("-c", "--config", required=True, help="path to canary YAML config")
    a.add_argument("--samples", help="read samples from a JSON file instead of querying Prometheus")
    a.add_argument("--prometheus-url", help="override prometheus.url from the config")
    a.add_argument("-f", "--format", choices=sorted(RENDERERS), default="text")
    a.add_argument("-o", "--output", help="also write the report to this file")
    a.add_argument(
        "--intervals",
        type=int,
        default=1,
        help="run the analysis this many times, stopping early on rollback",
    )
    a.add_argument("--wait", default="60s", help="time between intervals (default 60s)")

    v = sub.add_parser("validate", help="validate a config file")
    v.add_argument("-c", "--config", required=True)
    return p


def _source(cfg: Config, samples: str | None) -> Source:
    return FileSource(samples) if samples else PrometheusSource(cfg)


def _write_github_summary(report: Report) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(render_markdown(report))
    out = os.environ.get("GITHUB_OUTPUT")
    if out:
        with open(out, "a", encoding="utf-8") as fh:
            fh.write(f"verdict={report.verdict.value}\nscore={report.score}\n")


def _run_analyze(args: argparse.Namespace) -> int:
    cfg = load(args.config)
    if args.prometheus_url:
        cfg = replace(cfg, prometheus=replace(cfg.prometheus, url=args.prometheus_url.rstrip("/")))
    wait = parse_duration(args.wait)
    if args.intervals < 1:
        raise ConfigError("--intervals must be >= 1")

    report: Report | None = None
    for i in range(args.intervals):
        if i:
            time.sleep(wait)
        report = analyze(cfg, _source(cfg, args.samples))
        if args.intervals > 1:
            print(
                f"[interval {i + 1}/{args.intervals}] {report.verdict.value} "
                f"(score {report.score})",
                file=sys.stderr,
            )
        if report.verdict is not Verdict.PROMOTE:
            break  # promote only if every interval passes

    assert report is not None
    rendered = RENDERERS[args.format](report)
    print(rendered)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as fh:
            fh.write(rendered + "\n")
    _write_github_summary(report)
    return report.verdict.exit_code


def main(argv: Sequence[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        if args.command == "validate":
            cfg = load(args.config)
            print(f"OK: {len(cfg.metrics)} metrics, lookback {cfg.analysis.lookback_seconds}s")
            return 0
        return _run_analyze(args)
    except (ConfigError, SourceError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
