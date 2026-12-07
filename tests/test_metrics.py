"""Per-task counts, completion, cost and latency summaries."""

from __future__ import annotations

from typing import Any

import pytest

from agent_eval_harness.metrics import completion_rate, cost_latency, per_task_table, task_counts
from agent_eval_harness.stats import TaskCount
from agent_eval_harness.types import (
    OUTCOME_EXCLUDED,
    OUTCOME_FAIL,
    OUTCOME_PASS,
    STATUS_COMPLETED,
    STATUS_HARNESS_ERROR,
    Result,
)


def _r(
    task_id: str,
    attempt: int,
    outcome: str,
    *,
    config: str = "a",
    suite: str = "ops",
    category: str = "lookup",
    cost: float = 0.0,
    latency: float = 0.0,
    failure_type: str | None = None,
    **kw: Any,
) -> Result:
    status = STATUS_HARNESS_ERROR if outcome == OUTCOME_EXCLUDED else STATUS_COMPLETED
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
        cost_usd=cost,
        latency_ms=latency,
        **kw,
    )


def _mixed() -> list[Result]:
    return [
        _r("t1", 1, OUTCOME_PASS),
        _r("t1", 2, OUTCOME_FAIL),
        _r("t1", 3, OUTCOME_EXCLUDED),
        _r("t2", 1, OUTCOME_PASS),
        _r("t2", 2, OUTCOME_PASS, category="write"),
        _r("t3", 1, OUTCOME_FAIL, suite="bfcl"),
        _r("t1", 1, OUTCOME_PASS, config="b"),
    ]


def test_task_counts_leave_out_excluded_attempts() -> None:
    assert task_counts(_mixed(), "a") == [
        TaskCount("bfcl/t3", 0, 1),
        TaskCount("ops/t1", 1, 2),
        TaskCount("ops/t2", 2, 2),
    ]


def test_task_counts_filters() -> None:
    rows = _mixed()
    assert [c.task_id for c in task_counts(rows, "a", "ops")] == ["ops/t1", "ops/t2"]
    assert task_counts(rows, "a", "ops", "write") == [TaskCount("ops/t2", 1, 1)]
    assert task_counts(rows, "b") == [TaskCount("ops/t1", 1, 1)]
    assert task_counts(rows, "nobody") == []
    assert task_counts(rows, "a", suite="none") == []
    # A task whose only attempts were excluded has no count at all.
    assert task_counts([_r("t9", 1, OUTCOME_EXCLUDED)], "a") == []


def test_task_counts_key_by_suite_and_task() -> None:
    rows = [_r("same", 1, OUTCOME_PASS, suite="ops"), _r("same", 1, OUTCOME_FAIL, suite="bfcl")]
    assert task_counts(rows, "a") == [TaskCount("bfcl/same", 0, 1), TaskCount("ops/same", 1, 1)]


def test_completion_rate() -> None:
    rows = _mixed()
    assert completion_rate(rows, "a") == pytest.approx(5 / 6)
    assert completion_rate(rows, "a", "ops") == pytest.approx(4 / 5)
    assert completion_rate(rows, "a", "bfcl") == 1.0
    assert completion_rate(rows, "nobody") == 0.0
    assert completion_rate([], "a") == 0.0


def test_cost_latency_summary() -> None:
    rows = [
        _r(
            "t1",
            1,
            OUTCOME_PASS,
            cost=0.01,
            latency=100.0,
            input_tokens=10,
            output_tokens=2,
            steps=2,
            cost_basis="projected",
            latency_basis="simulated",
        ),
        _r(
            "t1",
            2,
            OUTCOME_FAIL,
            cost=0.03,
            latency=300.0,
            input_tokens=30,
            output_tokens=4,
            steps=4,
            cost_basis="billed",
            latency_basis="measured",
        ),
        _r(
            "t2",
            1,
            OUTCOME_PASS,
            cost=0.02,
            latency=200.0,
            input_tokens=20,
            output_tokens=3,
            steps=3,
            cost_basis="projected",
            latency_basis="simulated",
        ),
        _r("t2", 2, OUTCOME_EXCLUDED, cost=9.0, latency=9e6, input_tokens=999),
    ]
    summary = cost_latency(rows)
    assert summary == {
        "attempts": 3,
        "cost_basis": ["billed", "projected"],
        "latency_basis": ["measured", "simulated"],
        "cost_total_usd": pytest.approx(0.06),
        "cost_per_attempt_usd": pytest.approx(0.02),
        "cost_per_success_usd": pytest.approx(0.03),
        "latency_p50_ms": 200.0,
        "latency_p95_ms": 290.0,
        "latency_mean_ms": 200.0,
        "input_tokens": 60,
        "output_tokens": 9,
        "mean_steps": 3.0,
    }


def test_cost_latency_edge_cases() -> None:
    assert cost_latency([]) == {"attempts": 0}
    assert cost_latency([_r("t", 1, OUTCOME_EXCLUDED, cost=1.0)]) == {"attempts": 0}
    no_pass = cost_latency([_r("t", 1, OUTCOME_FAIL, cost=0.5, latency=10.0)])
    assert no_pass["cost_per_success_usd"] is None
    assert no_pass["latency_p50_ms"] == no_pass["latency_p95_ms"] == 10.0
    assert no_pass["cost_basis"] == ["none"] and no_pass["latency_basis"] == ["none"]


def test_cost_latency_rounding() -> None:
    rows = [_r("t", i, OUTCOME_PASS, cost=1 / 3, latency=1 / 3) for i in range(1, 4)]
    summary = cost_latency(rows)
    assert summary["cost_total_usd"] == 1.0
    assert summary["cost_per_attempt_usd"] == 0.33333333
    assert summary["latency_mean_ms"] == 0.3


def test_per_task_table() -> None:
    rows = [
        _r("t1", 1, OUTCOME_PASS, cost=0.02, latency=100.0),
        _r("t1", 2, OUTCOME_FAIL, cost=0.04, latency=300.0, failure_type="wrong_answer"),
        _r("t1", 3, OUTCOME_EXCLUDED, failure_type="harness_error"),
        _r("t1", 1, OUTCOME_FAIL, config="b", failure_type="wrong_answer"),
        _r("t2", 1, OUTCOME_EXCLUDED, category="write"),
        _r("t0", 1, OUTCOME_PASS, suite="bfcl", category="simple", latency=50.0),
    ]
    table = per_task_table(rows)
    assert [(r["suite"], r["task_id"], r["config"]) for r in table] == [
        ("bfcl", "t0", "a"),
        ("ops", "t1", "a"),
        ("ops", "t1", "b"),
        ("ops", "t2", "a"),
    ]
    t1 = table[1]
    assert t1 == {
        "suite": "ops",
        "task_id": "t1",
        "category": "lookup",
        "config": "a",
        "passes": 1,
        "attempts": 2,
        "excluded": 1,
        "cost_mean_usd": 0.03,
        "latency_p50_ms": 200.0,
        "latency_p95_ms": 290.0,
        "failure_types": {"wrong_answer": 1, "harness_error": 1},
    }
    t2 = table[3]
    assert t2["category"] == "write" and t2["attempts"] == 0 and t2["excluded"] == 1
    assert t2["cost_mean_usd"] is None and t2["latency_p50_ms"] is None
    assert t2["latency_p95_ms"] is None and t2["failure_types"] == {}
    assert per_task_table([]) == []
