"""Self-contained dashboard: CSP hashes, safe JSON embedding and no network loads."""

from __future__ import annotations

import base64
import hashlib
import json
import re
from importlib import resources
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agent_eval_harness import dashboard as dashboard_mod
from agent_eval_harness.config import parse_config
from agent_eval_harness.dashboard import (
    DashboardError,
    build_dashboard,
    content_security_policy,
    embed_json,
    write_dashboard,
)
from agent_eval_harness.report import build_report
from agent_eval_harness.runner import run

HOSTILE = [
    "</script><img src=x onerror=alert(1)>",
    "</SCRIPT >",
    "<!--",
    "<!-- </script> -->",
    "&amp;",
    "line separator",
    "para separator",
    "<script>alert(1)</script>",
    "]]>",
    "\\u003c already escaped",
]
GATE = {
    "schema_version": 1,
    "exit_code": 1,
    "verdict": "block",
    "reasons": ["r"],
    "suites": {"ops": {"blocked": True}},
}

JSON_BLOCK = re.compile(
    r'<script type="application/json" id="report-data">(.*?)</script>', re.DOTALL
)


def _report(**extra: Any) -> dict[str, Any]:
    return {"schema_version": 1, "configs": {}, **extra}


def _sha(text: str) -> str:
    return "sha256-" + base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode()


def _csp(html: str) -> dict[str, str]:
    match = re.search(r'<meta http-equiv="Content-Security-Policy" content="([^"]*)">', html)
    assert match is not None
    directives = {}
    for part in match.group(1).split(";"):
        name, _, value = part.strip().partition(" ")
        directives[name] = value
    return directives


def _blob(html: str) -> str:
    blocks = JSON_BLOCK.findall(html)
    assert len(blocks) == 1
    return str(blocks[0])


def test_csp_hashes_match_the_exact_inline_code() -> None:
    html = build_dashboard(_report())
    style = re.search(r"<style>(.*?)</style>", html, re.DOTALL)
    scripts = re.findall(r"<script>(.*?)</script>", html, re.DOTALL)
    assert style is not None and len(scripts) == 1
    csp = _csp(html)
    assert csp["script-src"] == f"'{_sha(scripts[0])}'"
    assert csp["style-src"] == f"'{_sha(style.group(1))}'"
    web = resources.files("agent_eval_harness").joinpath("web")
    assert scripts[0] == web.joinpath("app.js").read_text(encoding="utf-8")
    assert style.group(1) == web.joinpath("style.css").read_text(encoding="utf-8")


def test_csp_denies_everything_else() -> None:
    csp = _csp(build_dashboard(_report()))
    assert csp["default-src"] == "'none'" and csp["connect-src"] == "'none'"
    assert csp["base-uri"] == "'none'" and csp["form-action"] == "'none'"
    assert csp["img-src"] == "data:"
    assert "unsafe-inline" not in json.dumps(csp) and "unsafe-eval" not in json.dumps(csp)
    assert content_security_policy("a", "b").startswith("default-src 'none'")


def test_hostile_strings_never_appear_raw_in_the_data_block() -> None:
    report = _report(
        configs={h: {"label": h, "notes": HOSTILE} for h in HOSTILE},
        tasks=[{"task_id": h, "reason": h} for h in HOSTILE],
    )
    gates = {h: {**GATE, "reasons": HOSTILE} for h in HOSTILE[:3]}
    html = build_dashboard(report, gates)
    blob = _blob(html)
    for raw in ("<", ">", "&", " ", " ", "</script", "<!--"):
        assert raw not in blob
    assert json.loads(blob) == {"report": report, "gates": gates}
    # Only the two real script elements close in the page, and no comment opens.
    assert html.lower().count("</script") == 2
    assert "<!--" not in html
    assert " " not in html and " " not in html


def test_real_report_round_trips(tmp_path: Path) -> None:
    config = parse_config(
        {
            "schema_version": 1,
            "name": "dash",
            "attempts": 2,
            "output_dir": str(tmp_path),
            "agents": [
                {"name": "o", "provider": "oracle"},
                {"name": "b", "provider": "fixture", "profile": "fixture-brittle"},
            ],
        },
        env={},
    )
    run(config)
    report = build_report(tmp_path, resamples=50, reference=False)
    html = build_dashboard(report, {"demo gate": GATE})
    assert json.loads(_blob(html)) == {"report": report, "gates": {"demo gate": GATE}}


@pytest.mark.parametrize(
    "report",
    [
        {"schema_version": 2},
        {},
        {"schema_version": "1"},
        [1],
        "report",
        None,
    ],
)
def test_non_v1_report_is_refused(report: Any) -> None:
    with pytest.raises(DashboardError, match="schema_version 1"):
        build_dashboard(report)


@pytest.mark.parametrize(
    "decision",
    [
        {"exit_code": 0},
        {"suites": {}},
        [],
        "pass",
        None,
    ],
)
def test_malformed_gate_decision_is_refused(decision: Any) -> None:
    with pytest.raises(DashboardError, match="not a gate decision"):
        build_dashboard(_report(), {"g": decision})


def test_nan_is_refused() -> None:
    with pytest.raises(ValueError, match="JSON compliant"):
        build_dashboard(_report(value=float("nan")))


def test_page_loads_nothing_from_the_network() -> None:
    html = build_dashboard(_report(source="https://example.com/data.json"))
    style = re.search(r"<style>(.*?)</style>", html, re.DOTALL)
    script = re.search(r"<script>(.*?)</script>", html, re.DOTALL)
    assert style is not None and script is not None
    css, js = style.group(1), script.group(1)
    markup = JSON_BLOCK.sub("", html).replace(css, "").replace(js, "")
    # Markup: no attribute or element that fetches anything.
    assert not re.search(r"\b(src|href|srcset|action|poster|data|formaction)\s*=", markup, re.I)
    assert not re.search(
        r"<\s*(link|iframe|img|object|embed|base|audio|video|source|frame)\b", markup, re.I
    )
    # Stylesheet: no imports and no url() other than inline data.
    assert "@import" not in css
    assert all(u.strip("'\" ").startswith("data:") for u in re.findall(r"url\(([^)]*)\)", css))
    # Script: no network API, no markup parsing and no URL-bearing attribute.
    assert not re.search(r"\b(fetch|XMLHttpRequest|WebSocket|EventSource|sendBeacon|Worker)\b", js)
    assert not re.search(
        r"\bimport\s*\(|innerHTML|outerHTML|insertAdjacentHTML|document\.write", js
    )
    assert not re.search(r"\.(src|href|action)\s*=[^=]", js)
    assert not re.search(r"setAttribute(NS)?\([^)]*[\"'](src|href|xlink:href)[\"']", js)
    assert not re.search(r"[\"'](src|href|xlink:href)[\"']\s*:", js)
    # The only URL in the page is the SVG namespace, an identifier rather than a load.
    urls = set(re.findall(r"https?://[^\s\"'<>)]+", JSON_BLOCK.sub("", html)))
    assert urls <= {"http://www.w3.org/2000/svg"}
    # The report's own strings stay inert data inside the JSON block.
    assert "https://example.com/data.json" in _blob(html)


def test_inline_assets_that_could_break_out_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    real = dashboard_mod._asset

    def bad(which: str, text: str) -> Any:
        return lambda name: text if name == which else real(name)

    monkeypatch.setattr(dashboard_mod, "_asset", bad("app.js", "var a = '</SCRIPT>';"))
    with pytest.raises(DashboardError, match=r"app\.js"):
        build_dashboard(_report())
    monkeypatch.setattr(dashboard_mod, "_asset", bad("style.css", "/* <!-- */"))
    with pytest.raises(DashboardError, match=r"style\.css"):
        build_dashboard(_report())
    monkeypatch.setattr(dashboard_mod, "_asset", bad("style.css", "a{} </style>"))
    with pytest.raises(DashboardError, match=r"style\.css"):
        build_dashboard(_report())


def test_write_dashboard(tmp_path: Path) -> None:
    path = write_dashboard(tmp_path / "out" / "d.html", _report(), {"g": GATE})
    text = path.read_text("utf-8")
    assert text.startswith("<!doctype html>") and text == build_dashboard(_report(), {"g": GATE})


def test_embed_json_escapes() -> None:
    assert embed_json({"a": "<&>  "}) == '{"a":"\\u003c\\u0026\\u003e\\u2028\\u2029"}'
    assert embed_json({"b": 1, "a": "é"}) == '{"a":"é","b":1}'


@given(
    st.recursive(
        st.none() | st.booleans() | st.integers() | st.text(),
        lambda inner: (
            st.lists(inner, max_size=4) | st.dictionaries(st.text(max_size=6), inner, max_size=4)
        ),
        max_leaves=12,
    )
)
def test_embed_json_round_trips_and_never_leaks_markup(value: Any) -> None:
    text = embed_json(value)
    assert json.loads(text) == value
    for raw in ("<", ">", "&", " ", " "):
        assert raw not in text
