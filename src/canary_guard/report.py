"""Render analysis reports as text, JSON or GitHub-flavoured Markdown."""

from __future__ import annotations

import json
import math

from .analysis import Report, Status, Verdict

_ICON = {Status.PASS: "✅", Status.FAIL: "❌", Status.NODATA: "⚠️"}
_VERDICT_ICON = {Verdict.PROMOTE: "🟢", Verdict.ROLLBACK: "🔴", Verdict.INCONCLUSIVE: "🟡"}


def _num(x: float | None) -> str:
    if x is None:
        return "-"
    return f"{x:.4g}"


def _rel(x: float | None) -> str:
    if x is None:
        return "-"
    if math.isinf(x):
        return "+inf" if x > 0 else "-inf"
    return f"{x * 100:+.1f}%"


def render_json(r: Report) -> str:
    def default(o: object) -> object:
        if isinstance(o, float) and not math.isfinite(o):
            return str(o)
        raise TypeError(type(o).__name__)

    d = r.to_dict()
    for m in d["metrics"]:
        rc = m.get("relative_change")
        if isinstance(rc, float) and not math.isfinite(rc):
            m["relative_change"] = str(rc)
    return json.dumps(d, indent=2, default=default)


def render_text(r: Report) -> str:
    lines = [f"VERDICT: {r.verdict.value.upper()}  (score {r.score})", f"  {r.summary}", ""]
    header = f"{'metric':<22} {'status':<7} {'baseline':>10} {'canary':>10} {'change':>9} {'p':>8}"
    lines += [header, "-" * len(header)]
    for m in r.metrics:
        lines.append(
            f"{m.name:<22} {m.status.value:<7} {_num(m.baseline_mean):>10} "
            f"{_num(m.canary_mean):>10} {_rel(m.relative_change):>9} {_num(m.p_value):>8}"
        )
        for reason in m.reasons:
            lines.append(f"    - {reason}")
    return "\n".join(lines)


def render_markdown(r: Report) -> str:
    lines = [
        f"## {_VERDICT_ICON[r.verdict]} Canary analysis: **{r.verdict.value.upper()}**",
        "",
        f"Score **{r.score}** · {r.summary}",
        "",
        "| Metric | Status | Baseline | Canary | Change | p-value | Notes |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for m in r.metrics:
        crit = " (critical)" if m.critical else ""
        notes = "<br>".join(m.reasons) or ""
        lines.append(
            f"| `{m.name}`{crit} | {_ICON[m.status]} {m.status.value} | {_num(m.baseline_mean)} "
            f"| {_num(m.canary_mean)} | {_rel(m.relative_change)} | {_num(m.p_value)} | {notes} |"
        )
    return "\n".join(lines) + "\n"


RENDERERS = {"text": render_text, "json": render_json, "markdown": render_markdown}
