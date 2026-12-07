"""Records round-trip through JSON and refuse anything that drifted from the schema."""

from __future__ import annotations

import json
from typing import Any

import pytest

from agent_eval_harness.types import (
    EXCLUDED_STATUSES,
    FAILING_STATUSES,
    STATUSES,
    RecordError,
    Result,
    Task,
    ToolSpec,
    Trace,
    Usage,
    outcome_for_status,
)

TOOL: dict[str, Any] = {"name": "lookup", "description": "find", "parameters": {"type": "object"}}
TASK: dict[str, Any] = {
    "schema_version": 1,
    "id": "t-1",
    "suite": "ops",
    "category": "lookup",
    "prompt": "Find it.",
    "tools": [TOOL],
    "check": {"type": "contains", "value": "x"},
    "solution": {"answer": "x"},
    "max_steps": 6,
    "source": "unit test",
}
TRACE: dict[str, Any] = {
    "suite": "ops",
    "task_id": "t-1",
    "config": "cfg",
    "attempt": 2,
    "seed": 9,
    "agent_kind": "simulated",
    "status": "completed",
}
RESULT: dict[str, Any] = {
    "suite": "ops",
    "task_id": "t-1",
    "category": "lookup",
    "config": "cfg",
    "attempt": 2,
    "agent_kind": "simulated",
    "status": "completed",
    "outcome": "pass",
    "grader": "checker",
    "code": "ok",
    "reason": "matched",
}


def _json(data: Any) -> Any:
    return json.loads(json.dumps(data))


def test_task_round_trip() -> None:
    task = Task.from_dict(TASK)
    assert task.tools == (ToolSpec("lookup", "find", {"type": "object"}),)
    assert _json(task.to_dict()) == TASK
    assert Task.from_dict(_json(task.to_dict())) == task


def test_task_defaults() -> None:
    minimal = {k: TASK[k] for k in ("id", "suite", "category", "prompt", "check")}
    task = Task.from_dict(minimal)
    assert task.tools == () and task.solution == {} and task.max_steps == 12 and task.source == ""


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"extra": 1}, "unknown keys"),
        ({"schema_version": 2}, "unsupported schema_version"),
        ({"max_steps": 0}, "max_steps out of range"),
        ({"max_steps": 101}, "max_steps out of range"),
        ({"tools": [{"name": "x"}]}, "tool: missing keys"),
        ({"tools": [{**TOOL, "returns": {}}]}, "tool: unknown keys"),
        ({"tools": ["lookup"]}, "tool: expected an object"),
    ],
)
def test_task_refuses_drift(change: dict[str, Any], message: str) -> None:
    with pytest.raises(RecordError, match=message):
        Task.from_dict({**TASK, **change})


def test_task_requires_its_keys() -> None:
    with pytest.raises(RecordError, match=r"missing keys \['check'\]"):
        Task.from_dict({k: v for k, v in TASK.items() if k != "check"})
    with pytest.raises(RecordError, match="expected an object, got list"):
        Task.from_dict([])  # type: ignore[arg-type]


def test_tool_description_defaults() -> None:
    assert ToolSpec.from_dict({"name": "a", "parameters": {}}).description == ""


def test_usage_add_and_round_trip() -> None:
    total = Usage()
    total.add(Usage(1, 2, 3, 4, 1))
    total.add(Usage(10, 20, 30, 40, 1))
    assert total == Usage(11, 22, 33, 44, 2)
    assert Usage.from_dict(total.to_dict()) == total
    assert Usage.from_dict({"input_tokens": "7"}).input_tokens == 7
    with pytest.raises(RecordError, match="usage: unknown keys"):
        Usage.from_dict({"tokens": 1})


def test_trace_round_trip_and_helpers() -> None:
    events = [
        {"type": "model"},
        {"type": "tool_call", "name": "a"},
        {"type": "tool_result", "name": "a"},
        {"type": "tool_call", "name": "b"},
    ]
    trace = Trace(
        **TRACE,
        events=events,
        final_answer="x",
        usage=Usage(5, 6),
        cost_usd=0.25,
        cost_basis="projected",
        latency_ms=12.5,
        latency_basis="simulated",
        changes=[{"op": "cancel"}],
        steps=3,
        meta={"k": "v"},
    )
    data = _json(trace.to_dict())
    assert data["schema_version"] == 1
    assert Trace.from_dict(data) == trace
    assert trace.key == ("ops", "t-1", "cfg", 2)
    assert [e["name"] for e in trace.tool_calls()] == ["a", "b"]
    assert [e["name"] for e in trace.tool_results()] == ["a"]


def test_trace_defaults_from_minimal_record() -> None:
    trace = Trace.from_dict(dict(TRACE))
    assert trace.events == [] and trace.usage == Usage() and trace.cost_basis == "none"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("status", "finished"),
        ("agent_kind", "human"),
        ("cost_basis", "list_price"),
        ("latency_basis", "wall"),
    ],
)
def test_trace_refuses_unknown_enums(field: str, value: str) -> None:
    with pytest.raises(RecordError, match=f"unknown {field}"):
        Trace.from_dict({**TRACE, field: value})


@pytest.mark.parametrize(
    "change",
    [
        {"surprise": 1},
        {"schema_version": 3},
        {"usage": {"bogus": 1}},
    ],
)
def test_trace_refuses_drift(change: dict[str, Any]) -> None:
    with pytest.raises(RecordError):
        Trace.from_dict({**TRACE, **change})


def test_trace_requires_its_keys() -> None:
    with pytest.raises(RecordError, match=r"missing keys \['status'\]"):
        Trace.from_dict({k: v for k, v in TRACE.items() if k != "status"})


def test_result_round_trip() -> None:
    result = Result(**RESULT, failure_type=None, cost_usd=0.5, input_tokens=3)
    assert result.passed
    data = _json(result.to_dict())
    assert data["schema_version"] == 1 and Result.from_dict(data) == result
    assert Result.from_dict(dict(RESULT)) == Result(**RESULT)


def test_result_refuses_drift() -> None:
    with pytest.raises(RecordError, match="unknown outcome"):
        Result(**{**RESULT, "outcome": "maybe"})
    with pytest.raises(RecordError, match="unknown keys"):
        Result.from_dict({**RESULT, "score": 1})
    with pytest.raises(RecordError, match="missing keys"):
        Result.from_dict({k: v for k, v in RESULT.items() if k != "grader"})
    with pytest.raises(RecordError, match="unsupported schema_version"):
        Result.from_dict({**RESULT, "schema_version": 0})
    assert not Result(**{**RESULT, "outcome": "fail"}).passed


def test_outcome_for_status_covers_every_status() -> None:
    assert {s: outcome_for_status(s) for s in STATUSES} == {
        **dict.fromkeys(FAILING_STATUSES, "fail"),
        **dict.fromkeys(EXCLUDED_STATUSES, "excluded"),
        "completed": None,
    }
    with pytest.raises(RecordError, match="unknown status"):
        outcome_for_status("lost")
