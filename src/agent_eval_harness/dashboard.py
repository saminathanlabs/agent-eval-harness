"""Render a report as one self-contained HTML dashboard.

The page has no network access at all. Its stylesheet and script are inlined and
allowed by sha256 hashes in a Content-Security-Policy, and the report travels as
JSON inside a ``<script type="application/json">`` element with every character
that could end the element or confuse a parser escaped. The script builds the
DOM with ``textContent`` and ``createElementNS`` only, so report strings are never
parsed as markup.
"""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Mapping
from importlib import resources
from pathlib import Path
from typing import Any

from agent_eval_harness import __version__

SCHEMA_VERSION = 1

_JSON_ESCAPES = {
    "<": "\\u003c",
    ">": "\\u003e",
    "&": "\\u0026",
    " ": "\\u2028",
    " ": "\\u2029",
}


class DashboardError(ValueError):
    """Raised when the inputs cannot be turned into a dashboard."""


def _asset(name: str) -> str:
    return resources.files("agent_eval_harness").joinpath("web", name).read_text(encoding="utf-8")


def _sha256(text: str) -> str:
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return "sha256-" + base64.b64encode(digest).decode("ascii")


def embed_json(payload: Any) -> str:
    """Serialise ``payload`` so it can sit inside a script element safely."""
    text = json.dumps(payload, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":"))
    for raw, escaped in _JSON_ESCAPES.items():
        text = text.replace(raw, escaped)
    return text


def content_security_policy(script: str, style: str) -> str:
    return "; ".join(
        [
            "default-src 'none'",
            f"script-src '{_sha256(script)}'",
            f"style-src '{_sha256(style)}'",
            "img-src data:",
            "connect-src 'none'",
            "base-uri 'none'",
            "form-action 'none'",
        ]
    )


def _check_inline(name: str, text: str, closing: str) -> None:
    lowered = text.lower()
    if closing in lowered or "<!--" in lowered:
        raise DashboardError(f"{name} contains text that would end its inline element")


def build_dashboard(report: Mapping[str, Any],
                    gates: Mapping[str, Mapping[str, Any]] | None = None) -> str:
    """Return the dashboard HTML for ``report`` and optional gate decisions."""
    if not isinstance(report, Mapping) or report.get("schema_version") != SCHEMA_VERSION:
        raise DashboardError("report is not a schema_version 1 report")
    gates = dict(gates or {})
    for name, decision in gates.items():
        if not isinstance(decision, Mapping) or not {"exit_code", "suites"} <= decision.keys():
            raise DashboardError(f"gate decision {name!r} is not a gate decision file")

    style = _asset("style.css")
    script = _asset("app.js")
    _check_inline("style.css", style, "</style")
    _check_inline("app.js", script, "</script")
    data = embed_json({"report": report, "gates": gates})
    csp = content_security_policy(script, style)

    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{csp}">
<meta name="referrer" content="no-referrer">
<meta name="generator" content="agent-eval-harness {__version__}">
<title>Agent Eval Harness: calibration telemetry</title>
<style>{style}</style>
</head>
<body>
<header class="topbar"><div class="wrap">
<div class="brand">Agent<i>/</i>Eval Harness</div>
<div class="meta" id="meta">Loading report</div>
<button class="toggle" id="all-tables" type="button" aria-pressed="false">Show all tables</button>
</div></header>
<main id="main">
<section class="hero"><div class="wrap">
<div class="kicker">Calibration telemetry <span class="badge">SIMULATED</span></div>
<h1>Measure the agent.<br><em>Then measure the measurement.</em></h1>
<div class="hero-grid">
<div>
<p class="lede">An evaluation harness for tool-using agents. Every pass rate comes with an honest
95% interval, the regression gate compares runs task by task, and the harness checks its own
statistics against pass rates it planted.</p>
<div class="figure" id="hero-figure"></div>
</div>
<div id="hero-scene"></div>
</div>
<div class="strip">
<div><span class="badge">REAL</span><p>&tau;-bench trajectories recorded by the benchmark authors
for gpt-4o and Claude 3.5 Sonnet, and PandaLM human labels. Pinned commits, verified by
sha256.</p></div>
<div><span class="badge">SIMULATED</span><p>Three fixture agents with planted pass rates, run
through the real agent loop, tools and checkers. They test the harness, not any model.</p></div>
<div><span class="badge">PROJECTED</span><p>Fixture token counts priced at Claude list prices pinned
on 2026-12-07. Nothing was billed. Spend was $0.</p></div>
</div>
</div></section>
<noscript><div class="wrap"><p class="banner">This dashboard needs JavaScript to draw its charts.
Every number is also in report.md next to this file.</p></div></noscript>
</main>
<footer><div class="wrap">Built by agent-eval-harness {__version__}. This file is self-contained: it
makes no network requests and loads no fonts, scripts or images from anywhere. Full tables are in
report.md and report.json.</div></footer>
<script type="application/json" id="report-data">{data}</script>
<script>{script}</script>
</body>
</html>
"""


def write_dashboard(path: Path, report: Mapping[str, Any],
                    gates: Mapping[str, Mapping[str, Any]] | None = None) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(build_dashboard(report, gates), encoding="utf-8")
    return path
