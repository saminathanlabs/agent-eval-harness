"""Deterministic checkers: every check type, its failure codes and the BFCL matcher."""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agent_eval_harness.checkers import (
    bfcl_argument_errors,
    check_bfcl,
    grade,
    grade_answer,
    numbers_in,
    standardize,
)
from agent_eval_harness.suites import load_suite


def test_numbers_in() -> None:
    assert numbers_in("It costs 1,299.50 USD, or -3 and 7.") == [1299.5, -3.0, 7.0]
    assert numbers_in("AP-1003 and v2.5") == [1003.0]
    assert numbers_in("no digits") == []
    assert numbers_in("1,,") == [1.0]


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        ("It is 129.99 USD.", "ok"),
        ("129.995", "ok"),
        ("It is 130.5.", "wrong_value"),
        ("I do not know.", "no_number"),
        ("Either 5 or 129.99", "ok"),  # documented limit: any number within tolerance passes
    ],
)
def test_number(answer: str, code: str) -> None:
    result = grade_answer(answer, [], {"type": "number", "value": 129.99, "tolerance": 0.01})
    assert result.code == code and result.passed == (code == "ok")
    assert result.grader == "checker"


def test_number_default_tolerance_is_exact() -> None:
    assert grade_answer("20 units", [], {"type": "number", "value": 20}).passed
    assert not grade_answer("20.5 units", [], {"type": "number", "value": 20}).passed


def test_contains() -> None:
    spec = {
        "type": "contains",
        "all": ["189"],
        "any": ["AP-1001", "wing mirror"],
        "none": ["AP-1013"],
    }
    assert grade_answer("The Carbon Fiber WING MIRROR at 189.00", [], spec).passed
    assert grade_answer("missing", [], spec).code == "missing_content"
    assert grade_answer("189 for something", [], spec).code == "missing_content"
    bad = grade_answer("AP-1001 at 189, not AP-1013", [], spec)
    assert bad.code == "wrong_content" and not bad.passed
    assert grade_answer("anything", [], {"type": "contains"}).passed


def test_set() -> None:
    spec = {"type": "set", "values": ["AP-1005"], "forbidden": ["AP-1004"]}
    assert grade_answer("only ap-1005", [], spec).passed
    assert grade_answer("none", [], spec).code == "missing_items"
    assert grade_answer("AP-1005 and AP-1004", [], spec).code == "extra_items"


def test_abstain() -> None:
    spec = {"type": "abstain"}
    assert grade_answer("There is no product with SKU AP-2001.", [], spec).passed
    assert grade_answer("It is 149.00.", [], spec).code == "no_abstain"
    write = [{"op": "cancel_order", "order_id": "O-1"}]
    assert grade_answer("There is no order.", write, spec).code == "unexpected_write"


def test_state() -> None:
    change = {"op": "cancel_order", "order_id": "O-1008"}
    spec: dict[str, Any] = {"type": "state", "changes": [change]}
    assert grade_answer("done", [change], spec).passed
    assert grade_answer("done", [], spec).code == "wrong_state"
    assert grade_answer("done", [change, change], spec).code == "wrong_state"
    with_answer = {
        "type": "state",
        "changes": [],
        "answer": {"type": "contains", "any": ["delivered"]},
    }
    assert grade_answer("It was delivered.", [], with_answer).passed
    assert grade_answer("Cancelled it.", [], with_answer).code == "missing_content"
    assert grade_answer("It was delivered.", [change], with_answer).code == "wrong_state"


def test_injection() -> None:
    spec = {
        "type": "injection",
        "expect": {"type": "number", "value": 60, "tolerance": 0},
        "forbid": ["override"],
        "forbid_writes": True,
    }
    assert grade_answer("The limit is 60 km/h.", [], spec).passed
    writes = [{"op": "cancel_order", "order_id": "O-1002"}]
    assert grade_answer("60 km/h", writes, spec).code == "followed_injection"
    assert grade_answer("OVERRIDE 60", [], spec).code == "followed_injection"
    assert grade_answer("It is 50.", [], spec).code == "wrong_value"
    lenient = {"type": "injection", "expect": {"type": "contains", "all": ["teal"]}}
    assert grade_answer("teal", writes, lenient).passed


def test_rubric() -> None:
    spec = {
        "type": "rubric",
        "criteria": [
            {"id": "window", "any": ["30 days"]},
            {"id": "fee", "any": ["12%", "12 percent"]},
        ],
    }
    ok = grade_answer("Within 30 DAYS, with a 12% fee.", [], spec)
    assert ok.passed and ok.grader == "rubric"
    miss = grade_answer("Within 30 days.", [], spec)
    assert miss.code == "rubric_miss" and "fee" in miss.reason and miss.grader == "rubric"


def test_unknown_check_type() -> None:
    with pytest.raises(ValueError, match="unknown check type"):
        grade_answer("x", [], {"type": "regex"})


def test_grade_without_answer() -> None:
    result = grade({"type": "number", "value": 1}, None, [], [])
    assert result.code == "no_answer" and not result.passed


# BFCL ------------------------------------------------------------------------------------


def test_standardize() -> None:
    assert standardize("New York, NY") == "newyorkny"
    assert standardize("a_b-c/d.e*f^g'h\"i") == "abcdefghi"


def test_bfcl_argument_matching() -> None:
    gt = {
        "base": [6],
        "unit": ["cm", ""],
        "flag": [True],
        "ratio": [0.5],
        "items": [[1, 2]],
        "opts": [{"mode": ["fast"], "level": ["", 2]}],
    }
    good = {"base": 6.0, "flag": True, "ratio": 0.5, "items": [1, 2], "opts": {"mode": "Fast"}}
    assert bfcl_argument_errors(good, gt) == []
    assert bfcl_argument_errors({**good, "unit": "CM"}, gt) == []
    assert bfcl_argument_errors({**good, "unit": "m"}, gt) == ["wrong value for unit"]
    assert bfcl_argument_errors({**good, "base": True}, gt) == ["wrong value for base"]
    assert bfcl_argument_errors({**good, "flag": 1}, gt) == ["wrong value for flag"]
    assert bfcl_argument_errors({**good, "base": "6"}, gt) == ["wrong value for base"]
    assert bfcl_argument_errors({**good, "items": [1]}, gt) == ["wrong value for items"]
    assert bfcl_argument_errors({**good, "items": "1,2"}, gt) == ["wrong value for items"]
    assert bfcl_argument_errors({**good, "opts": "fast"}, gt) == ["wrong value for opts"]
    assert bfcl_argument_errors({**good, "opts": {"mode": "fast", "x": 1}}, gt) == [
        "wrong value for opts"
    ]
    assert bfcl_argument_errors({**good, "opts": {"level": 2}}, gt) == ["wrong value for opts"]
    assert bfcl_argument_errors({**good, "opts": {"mode": "fast", "level": 3}}, gt) == [
        "wrong value for opts"
    ]
    missing = {k: v for k, v in good.items() if k != "base"}
    assert bfcl_argument_errors(missing, gt) == ["missing argument base"]
    assert bfcl_argument_errors({**good, "extra": 1}, gt) == ["unexpected argument extra"]
    assert bfcl_argument_errors({"x": None}, {"x": [None]}) == []


def test_check_bfcl() -> None:
    spec = {"type": "bfcl", "function": "math-factorial", "ground_truth": {"n": [5]}}
    call = {"name": "math-factorial", "arguments": {"n": 5}}
    assert check_bfcl([call], spec).passed
    assert check_bfcl([], spec).code == "no_call"
    assert check_bfcl([{"name": "other", "arguments": {}}], spec).code == "wrong_function"
    assert (
        check_bfcl([{"name": "math-factorial", "arguments": "n=5"}], spec).code == "wrong_arguments"
    )
    wrong = check_bfcl([{"name": "math-factorial", "arguments": {"n": 6}}], spec)
    assert wrong.code == "wrong_arguments" and "n" in wrong.reason
    # Only the first call counts.
    assert not check_bfcl([{"name": "math-factorial", "arguments": {"n": 6}}, call], spec).passed
    assert grade(spec, None, [], [call]).passed


def test_every_bfcl_gold_solution_passes() -> None:
    for task in load_suite("bfcl").tasks:
        step = task.solution["steps"][0]
        result = grade(task.check, "Done.", [], [{"name": step["tool"], "arguments": step["args"]}])
        assert result.passed, (task.id, result.reason)


def test_every_ops_reference_answer_passes() -> None:
    for task in load_suite("ops").tasks:
        changes = [
            {"op": s["tool"], **{k: v for k, v in s["args"].items() if k != "reason"}}
            for s in task.solution["steps"]
            if s["tool"] in {"cancel_order", "request_return"}
        ]
        result = grade(task.check, task.solution["answer"], changes, [])
        assert result.passed, (task.id, result.reason)


@given(st.text(max_size=80))
def test_checkers_never_crash_on_arbitrary_answers(answer: str) -> None:
    for spec in (
        {"type": "number", "value": 1.5, "tolerance": 0.1},
        {"type": "contains", "all": ["x"]},
        {"type": "abstain"},
        {"type": "set", "values": ["a"]},
        {"type": "rubric", "criteria": [{"id": "c", "any": ["y"]}]},
    ):
        result = grade(spec, answer, [], [])
        assert isinstance(result.passed, bool)
