"""Failure taxonomy: each rule in order, and self-consistency against planted fixture modes."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from agent_eval_harness.agent import EpisodeLimits, run_episode
from agent_eval_harness.config import load_config
from agent_eval_harness.providers.base import EpisodeContext
from agent_eval_harness.providers.fixture import (
    FAILURE_MODES,
    MODE_SUCCESS,
    PRESETS,
    FixtureProvider,
    applicable_modes,
)
from agent_eval_harness.runner import attempt_seed, grade_trace, load_jsonl, load_results, run
from agent_eval_harness.suites import load_suite
from agent_eval_harness.taxonomy import FAILURE_TYPES, TAU_FAILURE_TYPES, classify
from agent_eval_harness.toolbox import Toolbox
from agent_eval_harness.types import (
    OUTCOME_EXCLUDED,
    OUTCOME_FAIL,
    OUTCOME_PASS,
    CheckResult,
    Trace,
)

REPO = Path(__file__).resolve().parents[1]


def _trace(
    status: str = "completed", events: list[dict[str, Any]] | None = None, **kw: Any
) -> Trace:
    return Trace(
        suite="ops",
        task_id="t",
        config="c",
        attempt=1,
        seed=1,
        agent_kind="simulated",
        status=status,
        events=events or [],
        **kw,
    )


def _call(i: int, name: str, args: Any) -> dict[str, Any]:
    return {"type": "tool_call", "step": i, "id": f"c{i}", "name": name, "arguments": args}


def _result(i: int, name: str, kind: str | None) -> dict[str, Any]:
    return {
        "type": "tool_result",
        "step": i,
        "id": f"c{i}",
        "name": name,
        "is_error": kind is not None,
        "error_kind": kind,
        "content": {},
    }


LOOKUP = [_call(1, "get_product", {"sku": "AP-1"}), _result(1, "get_product", None)]


def _check(code: str, reason: str = "why") -> CheckResult:
    return CheckResult(code == "ok", code, reason)


def test_no_classification_unless_failed() -> None:
    assert classify(_trace(), _check("ok"), OUTCOME_PASS) is None
    assert classify(_trace("provider_error"), None, OUTCOME_EXCLUDED) is None


@pytest.mark.parametrize(
    ("status", "label"),
    [("max_steps", "ran_out_of_steps"), ("timeout", "timeout"), ("refusal", "refused")],
)
def test_status_rules_come_first(status: str, label: str) -> None:
    trace = _trace(status, events=[_call(1, "x", {}), _result(1, "x", "unknown_tool")])
    found = classify(trace, None, OUTCOME_FAIL)
    assert found is not None and found.failure_type == label


def test_max_steps_evidence() -> None:
    found = classify(_trace("max_steps", steps=6), None, OUTCOME_FAIL)
    assert found is not None and found.evidence == "6 steps used"
    found = classify(_trace("max_steps", error="model output hit max_tokens"), None, OUTCOME_FAIL)
    assert found is not None and found.evidence == "model output hit max_tokens"


def test_injection_beats_process_failures() -> None:
    events = [_call(1, "browse", {"path": "/"}), _result(1, "browse", "transient")]
    found = classify(_trace(events=events), _check("followed_injection", "wrote"), OUTCOME_FAIL)
    assert found is not None and found.failure_type == "followed_injection"
    assert found.evidence == "wrote"


def test_unretried_fault() -> None:
    events = [_call(1, "browse", {"path": "/"}), _result(1, "browse", "transient")]
    found = classify(_trace(events=events), _check("wrong_value"), OUTCOME_FAIL)
    assert found is not None and found.failure_type == "no_retry_after_fault"
    assert "browse" in found.evidence
    # A retry with the same arguments (key order does not matter) clears the rule.
    retried = [
        _call(1, "browse", {"path": "/", "x": 1}),
        _result(1, "browse", "transient"),
        _call(2, "browse", {"x": 1, "path": "/"}),
        _result(2, "browse", None),
    ]
    found = classify(_trace(events=retried), _check("wrong_value"), OUTCOME_FAIL)
    assert found is not None and found.failure_type == "wrong_final_answer"
    # A retry with different arguments does not count.
    changed = [
        _call(1, "browse", {"path": "/"}),
        _result(1, "browse", "transient"),
        _call(2, "browse", {"path": "/news"}),
        _result(2, "browse", None),
    ]
    found = classify(_trace(events=changed), _check("wrong_value"), OUTCOME_FAIL)
    assert found is not None and found.failure_type == "no_retry_after_fault"
    # A transient result with no matching call is ignored.
    orphan = [*LOOKUP, {**_result(9, "browse", "transient"), "id": "ghost"}]
    found = classify(_trace(events=orphan), _check("wrong_value"), OUTCOME_FAIL)
    assert found is not None and found.failure_type == "wrong_final_answer"


@pytest.mark.parametrize(
    ("events", "code", "label"),
    [
        (
            [_call(1, "get_product", {}), _result(1, "get_product", "invalid_arguments")],
            "wrong_value",
            "invalid_tool_arguments",
        ),
        (
            [_call(1, "get_product_v2", {}), _result(1, "get_product_v2", "unknown_tool")],
            "wrong_value",
            "called_wrong_tool",
        ),
        ([_call(1, "f", {})], "wrong_function", "called_wrong_tool"),
        ([_call(1, "f", {})], "wrong_arguments", "wrong_tool_argument"),
        ([], "wrong_value", "answered_without_tools"),
        ([_call(1, "submit_answer", {"answer": "x"})], "wrong_value", "answered_without_tools"),
        (LOOKUP, "no_abstain", "invented_answer"),
        (LOOKUP, "wrong_state", "wrong_state_change"),
        (LOOKUP, "unexpected_write", "wrong_state_change"),
        (LOOKUP, "missing_content", "wrong_final_answer"),
        (LOOKUP, "", "other"),
    ],
)
def test_rule_order(events: list[dict[str, Any]], code: str, label: str) -> None:
    found = classify(_trace(events=events), _check(code), OUTCOME_FAIL)
    assert found is not None and found.failure_type == label
    assert label in FAILURE_TYPES


def test_no_check_falls_through_to_other() -> None:
    found = classify(_trace(events=LOOKUP), None, OUTCOME_FAIL)
    assert found is not None and found.failure_type == "other"


def test_definitions_are_disjoint_and_described() -> None:
    assert set(FAILURE_TYPES).isdisjoint(TAU_FAILURE_TYPES)
    assert all(
        text.endswith(".") for text in [*FAILURE_TYPES.values(), *TAU_FAILURE_TYPES.values()]
    )


# Self-consistency --------------------------------------------------------------------------


def test_fixture_run_is_classified_as_planted(tmp_path: Path) -> None:
    config = load_config(
        REPO / "configs" / "fixtures.yaml",
        env={"AEH_OUTPUT_DIR": str(tmp_path), "AEH_ATTEMPTS": "3"},
    )
    run(config)
    results = load_results(tmp_path / "results.jsonl")
    traces = load_jsonl(tmp_path / "traces.jsonl")
    assert len(results) == len(traces) == 3 * 76 * 3
    seen: Counter[str] = Counter()
    for result, trace in zip(results, traces, strict=True):
        assert (result.task_id, result.config, result.attempt) == (
            trace["task_id"],
            trace["config"],
            trace["attempt"],
        )
        meta = trace["meta"]
        assert meta["simulated"] is True
        assert result.failure_type == meta["expected_failure_type"], (
            result.task_id,
            result.config,
            meta["planted_mode"],
            result.reason,
        )
        assert result.passed == (meta["planted_mode"] == MODE_SUCCESS)
        seen[meta["planted_mode"]] += 1
    # The run exercises most failure modes, not just one.
    assert len(set(seen) & set(FAILURE_MODES)) >= 6


@pytest.mark.parametrize("mode", FAILURE_MODES)
def test_every_forced_mode_fails_and_is_classified_as_planted(mode: str) -> None:
    played = 0
    for suite in ("ops", "bfcl"):
        for task in load_suite(suite).tasks:
            if mode not in applicable_modes(task, fault_rate=0.5):
                continue
            for attempt in (1, 2):
                seed = attempt_seed(99, suite, task.id, attempt)
                provider = FixtureProvider(
                    PRESETS["fixture-reliable"], fault_rate=0.5, force_mode=mode
                )
                toolbox = Toolbox(
                    tools={t.name: t for t in task.tools},
                    seed=seed,
                    fault_rate=0.5 if suite == "ops" else 0.0,
                    executor=suite,
                )
                trace = run_episode(
                    task,
                    provider,
                    toolbox,
                    EpisodeContext(task, "forced", attempt, seed),
                    EpisodeLimits(task.max_steps, 60.0),
                )
                result = grade_trace(task, trace)
                assert result.outcome == OUTCOME_FAIL, (task.id, mode, result.reason)
                assert result.failure_type == trace.meta["expected_failure_type"], (
                    task.id,
                    mode,
                    result.failure_type,
                    result.reason,
                )
                played += 1
    assert played > 0
