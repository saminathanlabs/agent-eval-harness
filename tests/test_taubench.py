"""τ-bench importer and analysis: compaction, the ground-truth taxonomy and the bundled runs."""

from __future__ import annotations

import json
from typing import Any

import pytest

from agent_eval_harness.stats import TaskCount
from agent_eval_harness.suites import read_data_bytes
from agent_eval_harness.taubench import (
    DOMAINS,
    MODELS,
    SOURCE,
    TAU_FAULT,
    TAU_TYPES,
    analyze,
    canonical,
    classify,
    compact_trajectory,
    is_write,
    load_records,
    parse_arguments,
    task_counts_for,
)
from agent_eval_harness.taxonomy import TAU_FAILURE_TYPES

# Helpers -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "write"),
    [
        ("get_user_details", False),
        ("find_user_id_by_email", False),
        ("list_all_airports", False),
        ("search_direct_flight", False),
        ("calculate", False),
        ("think", False),
        ("transfer_to_human_agents", False),
        ("book_reservation", True),
        ("cancel_pending_order", True),
        ("exchange_delivered_order_items", True),
    ],
)
def test_is_write(name: str, write: bool) -> None:
    assert is_write(name) is write


def test_parse_arguments() -> None:
    assert parse_arguments('{"amount": 5.0, "id": "x"}') == {"amount": 5, "id": "x"}
    assert parse_arguments({"items": [1.0, 2.5, {"q": 3.0}]}) == {"items": [1, 2.5, {"q": 3}]}
    assert parse_arguments("not json") == "not json"
    assert parse_arguments(None) is None
    assert parse_arguments(4.0) == 4 and isinstance(parse_arguments(4.0), int)
    assert parse_arguments({1: "a"}) == {"1": "a"}


def test_canonical_is_order_free_and_compact() -> None:
    assert canonical({"b": 1.0, "a": [2.0, "é"]}) == '{"a":[2,"é"],"b":1}'
    assert canonical({"a": 1, "b": 2}) == canonical({"b": 2.0, "a": 1.0})


# compact_trajectory ------------------------------------------------------------------------


def _raw(**extra: Any) -> dict[str, Any]:
    record: dict[str, Any] = {
        "task_id": "7",
        "trial": 2,
        "reward": 1.0,
        "info": {
            "task": {
                "instruction": "x" * 700,
                "actions": [
                    {"name": "cancel_pending_order", "kwargs": {"order_id": "#W1", "amount": 10.0}},
                    {"name": "get_order_details"},
                ],
                "outputs": ["42"],
            },
            "reward_info": {"reward": 1.0, "info": {"r_actions": 1.0, "r_outputs": 1.0}},
        },
        "traj": [
            {"role": "system", "content": "policy text that must not be kept"},
            {"role": "user", "content": "please cancel"},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "c1",
                        "function": {
                            "name": "get_order_details",
                            "arguments": '{"order_id": "#W1"}',
                        },
                    },
                    {
                        "id": "c2",
                        "function": {
                            "name": "cancel_pending_order",
                            "arguments": {"order_id": "#W1", "amount": 10.0},
                        },
                    },
                ],
            },
            {"role": "tool", "tool_call_id": "c1", "content": "r" * 300},
            {"role": "tool", "tool_call_id": "c2", "content": "Error: order is delivered"},
            {"role": "assistant", "content": "done", "tool_calls": None},
            {"role": "user", "content": "###STOP###"},
        ],
    }
    record.update(extra)
    return record


def test_compact_trajectory_keeps_what_the_analysis_needs() -> None:
    out = compact_trajectory(_raw(), "gpt-4o", "retail")
    assert out["schema_version"] == 1
    assert out["model"] == "gpt-4o" and out["domain"] == "retail"
    assert out["task_id"] == 7 and out["trial"] == 2 and out["reward"] == 1.0
    assert out["complete"] is True and out["r_actions"] == 1.0 and out["r_outputs"] == 1.0
    assert out["instruction"] == "x" * 600
    assert out["gt_actions"] == [
        {"name": "cancel_pending_order", "kwargs": {"order_id": "#W1", "amount": 10}},
        {"name": "get_order_details", "kwargs": {}},
    ]
    assert out["gt_outputs"] == ["42"]
    assert out["turns"] == {"user": 2, "assistant": 2}
    first, second = out["calls"]
    assert first == {
        "name": "get_order_details",
        "kwargs": {"order_id": "#W1"},
        "error": False,
        "result": "r" * 160,
    }
    assert second["kwargs"] == {"order_id": "#W1", "amount": 10}
    assert second["error"] is True and second["result"] == "Error: order is delivered"
    assert "policy text" not in json.dumps(out)


def test_compact_trajectory_of_an_incomplete_episode() -> None:
    raw = _raw(reward=0.0)
    raw["info"] = {"task": {"instruction": "i"}}
    raw["traj"].append(
        {
            "role": "assistant",
            "tool_calls": [{"id": "missing", "function": {"name": "think", "arguments": "{}"}}],
        }
    )
    out = compact_trajectory(raw, "sonnet-35-new", "airline")
    assert out["model"] == "claude-3.5-sonnet-20241022"
    assert out["complete"] is False and out["r_actions"] is None and out["r_outputs"] is None
    assert out["gt_actions"] == [] and out["gt_outputs"] == []
    assert out["calls"][-1] == {"name": "think", "kwargs": {}, "error": False, "result": ""}
    bare = compact_trajectory({"task_id": 1, "trial": 0}, "gpt-4o", "retail")
    assert bare["calls"] == [] and bare["reward"] == 0.0 and bare["complete"] is False


# classify ----------------------------------------------------------------------------------


def _rec(
    calls: list[tuple[str, dict[str, Any], bool]],
    gt: list[tuple[str, dict[str, Any]]],
    **extra: Any,
) -> dict[str, Any]:
    record = {
        "reward": 0.0,
        "complete": True,
        "r_outputs": None,
        "gt_outputs": [],
        "gt_actions": [{"name": n, "kwargs": k} for n, k in gt],
        "calls": [{"name": n, "kwargs": k, "error": e} for n, k, e in calls],
    }
    record.update(extra)
    return record


GT = [
    ("get_order_details", {"order_id": "#W1"}),
    ("cancel_pending_order", {"order_id": "#W1", "reason": "no longer needed"}),
    ("modify_user_address", {"user_id": "u1", "zip": "10001"}),
]
CANCEL = ("cancel_pending_order", {"order_id": "#W1", "reason": "no longer needed"}, False)
MODIFY = ("modify_user_address", {"user_id": "u1", "zip": "10001"}, False)


def test_classify_passed() -> None:
    result = classify(_rec([], GT, reward=1.0))
    assert (result.failure_type, result.tau_fault, result.evidence) == (None, None, "passed")


def test_classify_incomplete_episode() -> None:
    result = classify(_rec([CANCEL, MODIFY], GT, complete=False))
    assert result.failure_type == "incomplete_episode" and result.tau_fault == "other"


def test_classify_unauthorized_write() -> None:
    long_kwargs = {"note": "z" * 200}
    result = classify(_rec([CANCEL, ("refund_order", long_kwargs, False)], GT))
    assert result.failure_type == "unauthorized_write"
    assert result.tau_fault == "called_wrong_tool"
    assert result.evidence.startswith("wrote refund_order(")
    assert "...)" in result.evidence
    assert result.evidence.endswith("ground truth has no refund_order")


def test_classify_ignores_failed_and_read_calls() -> None:
    # The unauthorized write errored and the read is not a write, so the episode is
    # judged on its successful writes alone.
    calls = [
        ("refund_order", {}, True),
        ("get_order_details", {"order_id": "#W9"}, False),
        CANCEL,
        MODIFY,
    ]
    result = classify(_rec(calls, GT, r_outputs=0.0, gt_outputs=["a", "b"]))
    assert result.failure_type == "missing_required_output"
    assert result.tau_fault == "goal_partially_completed"
    assert result.evidence == "writes correct; required outputs not given (2 expected)"


def test_classify_wrong_write_arguments() -> None:
    wrong = ("cancel_pending_order", {"order_id": "#W1", "reason": "ordered by mistake"}, False)
    result = classify(_rec([wrong, MODIFY], GT))
    assert result.failure_type == "wrong_write_arguments"
    assert result.tau_fault == "used_wrong_tool_argument"
    assert "arguments match no ground-truth cancel_pending_order" in result.evidence


def test_classify_numbers_compare_after_normalisation() -> None:
    gt = [("pay", {"amount": 10})]
    assert (
        classify(_rec([("pay", {"amount": 10.0}, False)], gt)).failure_type
        == "state_mismatch_other"
    )
    assert (
        classify(_rec([("pay", {"amount": "10"}, False)], gt)).failure_type
        == "wrong_write_arguments"
    )


def test_classify_no_write_taken() -> None:
    result = classify(_rec([("get_order_details", {"order_id": "#W1"}, False)], GT))
    assert result.failure_type == "no_write_taken" and result.tau_fault == "other"
    assert result.evidence == "made none of 2 required writes"


def test_classify_missing_write() -> None:
    result = classify(_rec([CANCEL], GT))
    assert result.failure_type == "missing_write"
    assert result.tau_fault == "goal_partially_completed"
    assert result.evidence == "1 of 2 required writes missing (modify_user_address)"


def test_classify_state_mismatch_other() -> None:
    duplicate = classify(_rec([CANCEL, CANCEL, MODIFY], GT))
    assert duplicate.failure_type == "state_mismatch_other" and duplicate.tau_fault == "other"
    # Writes match and the outputs scored 1: still graded wrong, so "other".
    assert (
        classify(_rec([CANCEL, MODIFY], GT, r_outputs=1.0)).failure_type == "state_mismatch_other"
    )
    # No writes required and none made.
    assert classify(_rec([], [("get_order_details", {})])).failure_type == "state_mismatch_other"


def test_tau_types_cover_the_taxonomy() -> None:
    assert tuple(TAU_FAULT) == TAU_TYPES
    assert set(TAU_TYPES) == set(TAU_FAILURE_TYPES)


# Loading and counting ----------------------------------------------------------------------


def _line(task_id: int, trial: int, reward: float, complete: bool = True) -> str:
    return json.dumps(
        {
            "schema_version": 1,
            "task_id": task_id,
            "trial": trial,
            "reward": reward,
            "complete": complete,
            "r_outputs": None,
            "gt_outputs": [],
            "gt_actions": [],
            "calls": [],
        }
    )


def test_load_records() -> None:
    records = load_records([_line(1, 0, 1.0), "", "   ", _line(2, 0, 0.0)])
    assert [r["task_id"] for r in records] == [1, 2]
    with pytest.raises(ValueError, match="schema_version"):
        load_records([json.dumps({"schema_version": 2})])
    with pytest.raises(ValueError, match="schema_version"):
        load_records([json.dumps({"task_id": 1})])


def test_task_counts_for() -> None:
    records = load_records(
        [
            _line(10, 0, 1.0),
            _line(2, 0, 0.0),
            _line(10, 1, 0.5),
            _line(2, 1, 1.0),
            _line(10, 2, 1.0),
            _line(2, 2, 0.0, False),
        ]
    )
    assert task_counts_for(records) == [TaskCount("2", 1, 3), TaskCount("10", 2, 3)]


# analyze -----------------------------------------------------------------------------------


def _run(rewards: dict[int, list[float]]) -> list[dict[str, Any]]:
    """Records per task and trial; a reward of -1 marks an incomplete episode."""
    lines = [_line(t, i, r, complete=r >= 0) for t, rs in rewards.items() for i, r in enumerate(rs)]
    records = load_records(lines)
    for r in records:
        r["reward"] = max(r["reward"], 0.0)
    return records


def test_analyze_small_runs() -> None:
    gpt = _run({1: [1.0, 0.0], 2: [0.0, 0.0], 3: [1.0, 1.0]})
    sonnet = _run({1: [1.0, 1.0], 2: [1.0, -1.0], 3: [1.0, 1.0]})
    airline = _run({1: [1.0, 1.0], 2: [0.0, 1.0]})
    out = analyze(
        {
            ("gpt-4o", "retail"): gpt,
            ("sonnet-35-new", "retail"): sonnet,
            ("gpt-4o", "airline"): airline,
        },
        resamples=50,
    )
    assert out["source"] == SOURCE and out["models"] == MODELS
    assert set(out["runs"]) == {"gpt-4o/airline", "gpt-4o/retail", "sonnet-35-new/retail"}
    run = out["runs"]["gpt-4o/retail"]
    assert run["model"] == "gpt-4o" and run["domain"] == "retail"
    assert run["tasks"] == 3 and run["trials_per_task"] == 2 and run["episodes"] == 6
    assert run["passes"] == 3 and run["incomplete_episodes"] == 0
    assert run["estimate"]["rate"] == pytest.approx(0.5)
    assert set(run["pass_hat_k"]) == set(run["pass_at_k"]) == {"1", "2"}
    assert run["pass_hat_k"]["2"]["mean"] == pytest.approx(1 / 3)
    assert run["pass_at_k"]["2"]["mean"] == pytest.approx(2 / 3)
    assert run["bootstrap"]["low"] <= run["estimate"]["rate"] <= run["bootstrap"]["high"]
    # No ground-truth writes and none made: every failure lands in the catch-all type.
    assert run["failure_types"] == {"state_mismatch_other": 3}
    assert run["tau_fault_types"] == {"other": 3}
    assert len(run["examples"]["state_mismatch_other"]) == 3
    sonnet_run = out["runs"]["sonnet-35-new/retail"]
    assert sonnet_run["incomplete_episodes"] == 1
    assert sonnet_run["failure_types"] == {"incomplete_episode": 1}
    # Only retail has both models, so only retail is compared.
    assert set(out["comparisons"]) == {"retail"}
    comp = out["comparisons"]["retail"]
    assert comp["candidate"] == MODELS["sonnet-35-new"] and comp["baseline"] == "gpt-4o"
    assert comp["difference"]["mean"] == pytest.approx((0.5 + 0.5 + 0.0) / 3)
    assert comp["difference"]["n_tasks"] == 3


def test_analyze_keeps_at_most_three_examples_per_type() -> None:
    runs = {("gpt-4o", "retail"): _run({t: [0.0, 0.0] for t in range(1, 4)})}
    out = analyze(runs, resamples=20)
    assert out["runs"]["gpt-4o/retail"]["failure_types"] == {"state_mismatch_other": 6}
    assert len(out["runs"]["gpt-4o/retail"]["examples"]["state_mismatch_other"]) == 3
    assert out["comparisons"] == {}


@pytest.fixture(scope="module")
def bundled() -> dict[str, Any]:
    runs = {
        (m, d): load_records(
            read_data_bytes(f"taubench/{m}-{d}.jsonl").decode("utf-8").splitlines()
        )
        for m in MODELS
        for d in DOMAINS
    }
    return analyze(runs, resamples=100)


@pytest.mark.parametrize(
    ("key", "tasks", "trials", "rate"),
    [
        ("gpt-4o/airline", 50, 4, 0.42),
        ("gpt-4o/retail", 115, 4, 0.604),
        ("sonnet-35-new/airline", 50, 8, 0.46),
        ("sonnet-35-new/retail", 115, 8, 0.692),
    ],
)
def test_bundled_pass_rates(
    bundled: dict[str, Any], key: str, tasks: int, trials: int, rate: float
) -> None:
    run = bundled["runs"][key]
    assert run["tasks"] == tasks and run["trials_per_task"] == trials
    assert run["episodes"] == tasks * trials
    assert round(run["estimate"]["rate"], 3) == rate
    assert round(run["pass_hat_k"]["1"]["mean"], 3) == rate
    est = run["estimate"]
    assert est["low"] < rate < est["high"] and est["n_tasks"] == tasks
    assert sum(run["failure_types"].values()) == run["episodes"] - run["passes"]
    assert set(run["failure_types"]) <= set(TAU_TYPES)


def test_bundled_pass_hat_k_for_gpt4o_retail(bundled: dict[str, Any]) -> None:
    hat = bundled["runs"]["gpt-4o/retail"]["pass_hat_k"]
    assert [round(hat[str(k)]["mean"], 3) for k in range(1, 5)] == [0.604, 0.491, 0.43, 0.383]
    at = bundled["runs"]["gpt-4o/retail"]["pass_at_k"]
    assert all(at[str(k)]["mean"] >= hat[str(k)]["mean"] for k in range(1, 5))


def test_bundled_paired_comparisons(bundled: dict[str, Any]) -> None:
    assert set(bundled["comparisons"]) == {"retail", "airline"}
    retail = bundled["comparisons"]["retail"]["difference"]
    assert retail["n_tasks"] == 115
    assert retail["mean"] == pytest.approx(0.692 - 0.604, abs=1e-3)
    airline = bundled["comparisons"]["airline"]["difference"]
    assert airline["n_tasks"] == 50
    assert airline["mean"] == pytest.approx(0.46 - 0.42, abs=1e-9)
    assert airline["low"] < 0.0 < airline["high"]  # not distinguishable on 50 tasks
