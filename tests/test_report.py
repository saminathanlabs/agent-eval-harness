"""report.json and report.md: built from a run directory, finite, escaped and complete."""

from __future__ import annotations

import json
import math
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from agent_eval_harness import SCHEMA_VERSION, __version__
from agent_eval_harness.config import parse_config
from agent_eval_harness.report import (
    REFERENCE_RUNS,
    _finite,
    build_report,
    fixture_validation,
    md,
    render_markdown,
    suite_stats,
    taxonomy_self_consistency,
    write_report,
)
from agent_eval_harness.runner import load_results, run
from agent_eval_harness.simulate import coverage_grid, gate_power
from agent_eval_harness.taxonomy import FAILURE_TYPES, TAU_FAILURE_TYPES
from agent_eval_harness.types import (
    OUTCOME_EXCLUDED,
    OUTCOME_FAIL,
    OUTCOME_PASS,
    STATUS_COMPLETED,
    STATUS_PROVIDER_ERROR,
    Result,
)


@pytest.fixture(scope="module")
def run_dir(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Path]:
    """A small offline run: two simulated agents, both suites, two attempts."""
    out = tmp_path_factory.mktemp("report-run")
    config = parse_config(
        {
            "schema_version": 1,
            "name": "report-test",
            "suites": ["ops", "bfcl"],
            "attempts": 2,
            "seed": 11,
            "fault_rate": 0.1,
            "concurrency": 8,
            "output_dir": str(out),
            "agents": [
                {"name": "steady", "provider": "fixture", "profile": "fixture-reliable"},
                {"name": "shaky", "provider": "fixture", "profile": "fixture-brittle"},
            ],
        },
        env={},
    )
    run(config)
    yield out


@pytest.fixture(scope="module")
def report(run_dir: Path) -> dict[str, Any]:
    return build_report(run_dir, resamples=100, reference=False)


@pytest.fixture(scope="module")
def full_report(run_dir: Path) -> dict[str, Any]:
    simulation = {
        "coverage_grid": coverage_grid(tasks=(5,), means=(0.5,), reps=20),
        "gate_power": gate_power(deltas=(0.0, 0.1), tasks=10, reps=20),
    }
    return build_report(run_dir, resamples=100, reference=True, simulation=simulation)


def _strict_json(data: Any) -> Any:
    return json.loads(json.dumps(data, allow_nan=False))


# The report from a real run ----------------------------------------------------------------


def test_report_structure(report: dict[str, Any]) -> None:
    assert report["schema_version"] == SCHEMA_VERSION
    assert report["generated_by"] == f"agent-eval-harness {__version__}"
    assert report["run"]["run_name"] == "report-test"
    assert set(report["run"]["suites"]) == {"ops", "bfcl"}
    assert report["attempts_per_task"] == 2
    assert report["agent_order"] == ["steady", "shaky"]
    assert set(report["configs"]) == {"steady", "shaky"}
    assert report["failure_type_definitions"] == FAILURE_TYPES
    assert report["tau_failure_type_definitions"] == TAU_FAILURE_TYPES
    assert "taubench" not in report and "agreement" not in report
    assert "simulation" not in report
    assert len(report["tasks"]) == 76 * 2


def test_report_config_sections(report: dict[str, Any]) -> None:
    steady = report["configs"]["steady"]
    assert steady["provider"] == "fixture" and steady["agent_kind"] == "simulated"
    assert steady["overall"]["n_tasks"] == 76 and steady["overall"]["n_attempts"] == 152
    ops = steady["suites"]["ops"]
    assert ops["tasks"] == 36 and ops["attempts_per_task"] == 2
    assert set(ops["pass_at_k"]) == {"1", "2"} and set(ops["pass_hat_k"]) == {"1", "2"}
    assert ops["pass_at_k"]["1"]["mean"] == pytest.approx(ops["estimate"]["rate"])
    assert ops["pass_hat_k"]["2"]["mean"] <= ops["estimate"]["rate"]
    assert ops["completion_rate"] == 1.0
    assert ops["bootstrap"]["low"] <= ops["estimate"]["rate"] <= ops["bootstrap"]["high"]
    assert ops["categories"] and all(c["n_tasks"] >= 1 for c in ops["categories"].values())
    assert ops["cost_latency"]["attempts"] == 72
    est = ops["estimate"]
    assert 0.0 <= est["low"] <= est["rate"] <= est["high"] <= 1.0
    for name in ("steady", "shaky"):
        failures = report["configs"][name]["failure_types"]
        assert set(failures) <= set(FAILURE_TYPES)


def test_report_comparisons(report: dict[str, Any]) -> None:
    comps = report["comparisons"]
    # Suites in manifest order (the manifest is written with sorted keys).
    assert [(c["candidate"], c["baseline"], c["suite"]) for c in comps] == [
        ("shaky", "steady", "bfcl"),
        ("shaky", "steady", "ops"),
    ]
    for c in comps:
        d = c["difference"]
        assert d["low"] <= d["mean"] <= d["high"] and d["n_tasks"] in (36, 40)


def test_report_fixture_validation(report: dict[str, Any]) -> None:
    validation = report["fixture_validation"]
    assert set(validation) == {"steady", "shaky"}
    for by_suite in validation.values():
        assert set(by_suite) == {"ops", "bfcl"}
        for v in by_suite.values():
            assert 0.0 < v["planted"] < 1.0
            assert v["covered"] == (v["low"] <= v["planted"] <= v["high"])
    consistency = report["taxonomy_self_consistency"]
    assert 0 <= consistency["agree"] <= consistency["total"]
    assert consistency["total"] > 0
    assert consistency["note"].startswith("self-consistency only")


def test_report_json_is_finite(report: dict[str, Any], tmp_path: Path) -> None:
    assert _strict_json(report) == report
    json_path, md_path = write_report(report, tmp_path / "out")
    assert json_path == tmp_path / "out" / "report.json"
    assert md_path == tmp_path / "out" / "report.md"
    assert json.loads(json_path.read_text("utf-8")) == report
    assert md_path.read_text("utf-8") == render_markdown(report)


def test_report_markdown(report: dict[str, Any]) -> None:
    text = render_markdown(report)
    assert text.startswith("# Agent eval report\n")
    assert f"Run report-test, config hash `{report['run']['config_hash'][:12]}`" in text
    assert "2 attempts per task" in text
    for heading in (
        "## What is real and what is simulated",
        "## Pass rate by configuration (95% clustered interval)",
        "## Interval check against planted truth (simulated agents)",
        "## Failure taxonomy (counts of failed attempts)",
    ):
        assert heading in text
    assert "| Harness run | simulated agents |" in text
    assert "| steady | ops | 36 |" in text and "| shaky | bfcl | 40 |" in text
    assert "(k=2)" in text and " USD (projected) |" in text
    assert "τ-bench" not in text and "## Simulation checks" not in text
    # Every non-empty failure-taxonomy row lists both configurations' counts.
    header = "| Type | steady | shaky | Meaning |"
    assert header in text


# Reference analyses and simulation sections ------------------------------------------------


def test_full_report_includes_reference_and_simulation(full_report: dict[str, Any]) -> None:
    assert _strict_json(full_report) == full_report
    tb = full_report["taubench"]
    assert {f"{m}/{d}" for m, d in REFERENCE_RUNS} == set(tb["runs"])
    assert round(tb["runs"]["gpt-4o/retail"]["estimate"]["rate"], 3) == 0.604
    ag = full_report["agreement"]
    assert round(ag["judges"]["gpt35"]["kappa"], 3) == 0.476
    assert round(ag["judges"]["pandalm7b"]["kappa"], 3) == 0.435
    assert len(full_report["simulation"]["coverage_grid"]) == 1


def test_full_report_markdown(full_report: dict[str, Any]) -> None:
    text = render_markdown(full_report)
    assert "| τ-bench analysis | recorded trajectories" in text
    assert "## τ-bench: real models, recorded trajectories" in text
    assert "| gpt-4o | retail | 115 × 4 | 60.4% (" in text
    assert "| claude-3.5-sonnet-20241022 | airline | 50 × 8 | 46.0% (" in text
    assert (
        "Paired difference on retail (claude-3.5-sonnet-20241022 minus gpt-4o, 115 shared tasks)"
    ) in text
    assert "## Judge agreement on human labels (PandaLM)" in text
    assert "| annotator1\\_vs\\_annotator2 | 0.852 (" in text
    assert "| GPT-3.5 (gpt-3.5-turbo) vs human majority | 0.476 (" in text
    assert "misses the 0.6 bar |" in text
    assert "## Simulation checks (seeded)" in text
    assert "| 5 | 0.50 |" in text
    assert "Gate block rate by true drop (10 tasks, 5 attempts, tolerance 0.02):" in text
    assert "| 0.10 |" in text


# A hand-built run with edge cases ----------------------------------------------------------


def _result(
    config: str,
    suite: str,
    task_id: str,
    attempt: int,
    outcome: str,
    *,
    failure_type: str | None = None,
    category: str = "lookup",
) -> dict[str, Any]:
    status = STATUS_PROVIDER_ERROR if outcome == OUTCOME_EXCLUDED else STATUS_COMPLETED
    return Result(
        suite=suite,
        task_id=task_id,
        category=category,
        config=config,
        attempt=attempt,
        agent_kind="simulated",
        status=status,
        outcome=outcome,
        grader="checker",
        code="x",
        reason="",
        failure_type=failure_type,
        cost_usd=0.01,
        cost_basis="projected",
        latency_ms=10.0 * attempt,
        latency_basis="simulated",
    ).to_dict()


def _hand_run(tmp_path: Path, **manifest_extra: Any) -> Path:
    manifest = {
        "schema_version": 1,
        "run_name": "evil|name <b>*x*",
        "config": {"attempts": 2},
        "config_hash": "abcdef0123456789",
        "suites": {"s1": {"sha256": "1", "tasks": 1}, "s2": {"sha256": "2", "tasks": 1}},
        "agents": {
            "b": {"provider": "fixture", "label": "B | <i>", "agent_kind": "simulated"},
            "a": {"provider": "fixture", "label": "A", "agent_kind": "simulated"},
        },
        "planted_rates": {},
        "git_commit": None,
        **manifest_extra,
    }
    results = [
        _result("a", "s1", "t1", 1, OUTCOME_PASS),
        _result("a", "s1", "t1", 2, OUTCOME_FAIL, failure_type="wrong_final_answer"),
        _result("a", "s1", "t9", 1, OUTCOME_EXCLUDED, failure_type="other", category="write"),
        _result("a", "s2", "t2", 1, OUTCOME_EXCLUDED, failure_type="other"),
        _result("a", "s2", "t2", 2, OUTCOME_EXCLUDED, failure_type="other"),
        _result("b", "s1", "t1", 1, OUTCOME_EXCLUDED),
    ]
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (tmp_path / "results.jsonl").write_text(
        "\n".join(json.dumps(r) for r in results) + "\n\n", encoding="utf-8"
    )
    (tmp_path / "traces.jsonl").write_text("", encoding="utf-8")
    return tmp_path


def test_edge_cases_stay_finite(tmp_path: Path) -> None:
    report = build_report(_hand_run(tmp_path), resamples=50, reference=False)
    assert _strict_json(report) == report
    # No agent_order: configurations in name order.
    assert report["agent_order"] == ["a", "b"]
    a = report["configs"]["a"]
    # One task: the clustered SE is undefined (NaN), written as null.
    assert a["suites"]["s1"]["tasks"] == 1
    assert a["suites"]["s1"]["estimate"]["se"] is None
    assert a["suites"]["s1"]["estimate"]["method"] == "wilson-single-task"
    assert a["suites"]["s1"]["pass_hat_k"]["1"]["se"] is None
    # A category whose attempts were all excluded gets no estimate.
    assert set(a["suites"]["s1"]["categories"]) == {"lookup"}
    assert a["suites"]["s1"]["completion_rate"] == pytest.approx(2 / 3)
    # Every attempt excluded: no tasks, no estimate.
    assert a["suites"]["s2"] == {"tasks": 0}
    assert report["configs"]["b"]["overall"] is None
    assert report["configs"]["b"]["cost_latency"] == {"attempts": 0}
    assert a["failure_types"] == {"other": 3, "wrong_final_answer": 1}
    assert report["comparisons"] == []
    assert "fixture_validation" not in report


def test_markdown_escapes_text_from_data(tmp_path: Path) -> None:
    report = build_report(_hand_run(tmp_path), resamples=50, reference=False)
    text = render_markdown(report)
    assert "Run evil\\|name &lt;b&gt;\\*x\\*, config hash `abcdef012345`" in text
    assert "<b>" not in text
    assert "| a | s1 | 1 |" in text and "| b |" not in text.split("## Failure taxonomy")[0]
    assert "| wrong\\_final\\_answer | 1 | 0 | Used the tools but gave a wrong" in text
    assert "| other | 3 | 0 | None of the rules above matched. |" in text
    assert "| timeout |" not in text  # types nobody hit are left out


def test_markdown_simulation_without_gate_power(report: dict[str, Any]) -> None:
    sim = {"coverage_grid": coverage_grid(tasks=(5,), means=(0.5,), reps=10)}
    text = render_markdown({**report, "simulation": sim})
    assert "## Simulation checks (seeded)" in text and "| 5 | 0.50 |" in text
    assert "Gate block rate" not in text


def test_suite_stats_with_no_counts() -> None:
    assert suite_stats([], "a", "s", 2, 10) == {"tasks": 0}


# Helpers -----------------------------------------------------------------------------------


def test_finite_replaces_nan_and_infinity_everywhere() -> None:
    data = {
        "a": math.nan,
        "b": [math.inf, (1.0, -math.inf)],
        "c": {"d": 1, "e": "x"},
        "f": None,
        "g": 2.5,
    }
    assert _finite(data) == {
        "a": None,
        "b": [None, [1.0, None]],
        "c": {"d": 1, "e": "x"},
        "f": None,
        "g": 2.5,
    }


@pytest.mark.parametrize(
    ("text", "escaped"),
    [
        ("a|b", "a\\|b"),
        ("*bold*", "\\*bold\\*"),
        ("_x_", "\\_x\\_"),
        ("`code`", "\\`code\\`"),
        ("[link](u)", "\\[link\\](u)"),
        ("<script>", "&lt;script&gt;"),
        ("a & b", "a &amp; b"),
        ("# title", "\\# title"),
        ("two\nlines", "two lines"),
        ("back\\slash", "back\\\\slash"),
        (42, "42"),
        ("plain", "plain"),
    ],
)
def test_md_escapes_markdown(text: Any, escaped: str) -> None:
    assert md(text) == escaped


def test_fixture_validation_skips_missing_suites() -> None:
    configs = {
        "a": {
            "suites": {
                "s1": {"tasks": 2, "estimate": {"rate": 0.5, "low": 0.3, "high": 0.7}},
                "s2": {"tasks": 0},
            }
        }
    }
    planted = {
        "a": {"s1": {"t1": 0.2, "t2": 0.4}, "s2": {"t3": 0.9}, "s3": {"t4": 0.1}},
        "ghost": {"s1": {"t1": 0.5}},
    }
    out = fixture_validation(configs, planted)
    assert out == {
        "a": {
            "s1": {
                "planted": pytest.approx(0.3),
                "measured": 0.5,
                "low": 0.3,
                "high": 0.7,
                "covered": True,
            }
        },
        "ghost": {},
    }


def test_taxonomy_self_consistency() -> None:
    results = [
        Result.from_dict(_result("a", "s", f"t{i}", 1, OUTCOME_FAIL, failure_type=ft))
        for i, ft in enumerate(["wrong_answer", "wrong_answer", "timeout", None])
    ]
    traces = [
        {
            "suite": "s",
            "task_id": "t0",
            "config": "a",
            "attempt": 1,
            "meta": {"expected_failure_type": "wrong_answer"},
        },
        {
            "suite": "s",
            "task_id": "t1",
            "config": "a",
            "attempt": 1,
            "meta": {"expected_failure_type": "ran_out_of_steps"},
        },
        {"suite": "s", "task_id": "t2", "config": "a", "attempt": 1, "meta": {}},
        {
            "suite": "s",
            "task_id": "t3",
            "config": "a",
            "attempt": 1,
            "meta": {"expected_failure_type": None},
        },
    ]
    out = taxonomy_self_consistency(traces, results)
    assert out["agree"] == 2 and out["total"] == 3
    assert out["mismatches"] == {"ran_out_of_steps -> wrong_answer": 1}


def test_build_report_reads_results_from_disk(run_dir: Path, report: dict[str, Any]) -> None:
    results = load_results(run_dir / "results.jsonl")
    assert sum(r["passes"] for r in report["tasks"]) == sum(
        r.outcome == OUTCOME_PASS for r in results
    )
