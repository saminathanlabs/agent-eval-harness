"""The calculator's bounded arithmetic: what it computes and everything it refuses."""

from __future__ import annotations

import math
from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agent_eval_harness import safe_math
from agent_eval_harness.safe_math import (
    MAX_EXPONENT,
    MAX_EXPRESSION_LENGTH,
    MAX_MAGNITUDE,
    MAX_NODES,
    MAX_ROUND_DIGITS,
    CalculatorError,
    evaluate,
)


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("2+3", 5.0),
        ("4*10.40", 41.6),
        ("2*(3+4)", 14.0),
        ("10-12", -2.0),
        ("7/2", 3.5),
        ("7//2", 3.0),
        ("-7//2", -4.0),
        ("7%3", 1.0),
        ("2**10", 1024.0),
        ("2^10", 1024.0),  # caret is read as power, the way people type it
        ("-2**2", -4.0),
        ("+3", 3.0),
        ("--3", 3.0),
        ("1_000*2", 2000.0),
        ("2**-2", 0.25),
        ("2**0.5", math.sqrt(2.0)),
        ("abs(-3)", 3.0),
        ("min(3, 1, 2)", 1.0),
        ("max(1.5, 2)", 2.0),
        ("sqrt(16)", 4.0),
        ("max(1, 2, 3, 4, 5, 6, 7, 8)", 8.0),
        ("10**15", 1e15),
        ("-(10**15)", -1e15),
        ("1 + 1 ", 2.0),
    ],
)
def test_allowed_arithmetic(expression: str, expected: float) -> None:
    value = evaluate(expression)
    assert isinstance(value, float)
    assert value == pytest.approx(expected)


def test_float_rounding_is_ordinary_float_arithmetic() -> None:
    assert evaluate("0.1+0.2") == pytest.approx(0.3)
    assert evaluate("1/3") == pytest.approx(0.333333333333)


@pytest.mark.parametrize(
    ("expression", "expected"),
    [
        ("round(3.14159, 2)", 3.14),
        ("round(2.5)", 2.0),  # banker's rounding, as Python does
        ("round(3.5)", 4.0),
        ("round(7, 1)", 7.0),
        ("round(2.675, 2)", 2.67),  # binary floating point, as Python does
        ("round(1/3, 12)", 0.333333333333),
        ("round(1234.5678, 2.0)", 1234.57),
    ],
)
def test_round(expression: str, expected: float) -> None:
    assert evaluate(expression) == expected


@pytest.mark.parametrize("expression", ["round(1.5, 2.5)", "round(1.5, 13)", "round(1.5, -1)"])
def test_round_digits_are_bounded(expression: str) -> None:
    with pytest.raises(CalculatorError, match=f"integer from 0 to {MAX_ROUND_DIGITS}"):
        evaluate(expression)


@pytest.mark.parametrize(
    ("expression", "message"),
    [
        ("x", "unsupported syntax: Name"),
        ("pi * 2", "unsupported syntax: Name"),
        ("(1).real", "unsupported syntax: Attribute"),
        ("().__class__", "unsupported syntax: Attribute"),
        ("math.sqrt(4)", "unsupported syntax: Call"),
        ("lambda: 1", "unsupported syntax: Lambda"),
        ("[x for x in (1, 2)]", "unsupported syntax: ListComp"),
        ("{x for x in (1, 2)}", "unsupported syntax: SetComp"),
        ("sum(x for x in (1, 2))", "function is not allowed"),
        ("(1, 2)", "unsupported syntax: Tuple"),
        ("[1, 2]", "unsupported syntax: List"),
        ("1 if 1 else 2", "unsupported syntax: IfExp"),
        ("1 < 2", "unsupported syntax: Compare"),
        ("1 and 2", "unsupported syntax: BoolOp"),
        ("~1", "unsupported syntax: UnaryOp"),
        ("not 1", "unsupported syntax: UnaryOp"),
        ("1 << 2", "unsupported syntax: BinOp"),
        ("1 & 2", "unsupported syntax: BinOp"),
        ("(x := 1)", "unsupported syntax: NamedExpr"),
        ("'a'", "only numbers are allowed"),
        ("b'a'", "only numbers are allowed"),
        ("True", "only numbers are allowed"),
        ("None", "only numbers are allowed"),
        ("1j", "only numbers are allowed"),
        ("__import__('os')", "function is not allowed"),
        ("eval('1')", "function is not allowed"),
        ("pow(2, 3)", "function is not allowed"),
        ("round(2.5, ndigits=1)", "function is not allowed"),
        ("max()", "wrong number of arguments"),
        ("max(1, 2, 3, 4, 5, 6, 7, 8, 9)", "wrong number of arguments"),
    ],
)
def test_rejected_syntax(expression: str, message: str) -> None:
    with pytest.raises(CalculatorError, match=message.replace("(", r"\(")):
        evaluate(expression)


@pytest.mark.parametrize("expression", ["1 +", "", "   ", ")(", "1\x00", "2 3", "import os"])
def test_unparseable_input(expression: str) -> None:
    with pytest.raises(CalculatorError, match="could not parse"):
        evaluate(expression)


def test_surrounding_whitespace_is_ignored() -> None:
    assert evaluate("  1 + 1") == 2.0
    assert evaluate("\t3 * 4\n") == 12.0


@pytest.mark.parametrize("value", [5, 2.0, None, b"1+1", ["1"]])
def test_non_string_input(value: Any) -> None:
    with pytest.raises(CalculatorError, match="must be a string"):
        evaluate(value)


# Limits ------------------------------------------------------------------------------------


def test_length_limit() -> None:
    at_limit = "1." + "0" * (MAX_EXPRESSION_LENGTH - 2)
    assert len(at_limit) == MAX_EXPRESSION_LENGTH and evaluate(at_limit) == 1.0
    with pytest.raises(CalculatorError, match=f"longer than {MAX_EXPRESSION_LENGTH}"):
        evaluate(at_limit + "0")


def test_deep_parentheses_within_the_length_limit() -> None:
    assert evaluate("(" * 99 + "1" + ")" * 99) == 1.0


def test_node_limit() -> None:
    # "1" plus n copies of "+1" has 2 + 3n nodes (Expression, Constant, BinOp, Add, ...).
    ok = "1" + "+1" * ((MAX_NODES - 2) // 3)
    assert evaluate(ok) == (MAX_NODES - 2) // 3 + 1
    with pytest.raises(CalculatorError, match="too complex"):
        evaluate(ok + "+1")
    with pytest.raises(CalculatorError, match="too complex"):
        evaluate("-" * 150 + "1")


def test_exponent_limit() -> None:
    assert evaluate(f"0.5**{MAX_EXPONENT}") == pytest.approx(0.5**MAX_EXPONENT)
    assert evaluate(f"1**-{MAX_EXPONENT}") == 1.0
    for expression in (f"2**{MAX_EXPONENT + 1}", f"2**-{MAX_EXPONENT + 1}", "9**9**9", "2^100"):
        with pytest.raises(CalculatorError, match=r"exponent too large|out of range"):
            evaluate(expression)
    with pytest.raises(CalculatorError, match="exponent too large"):
        evaluate("1**65")


@pytest.mark.parametrize(
    "expression",
    [
        "10**15+1",
        "1e16",
        "-1e16",
        "2**64",
        "1e15*10",
        "999999*999999*999999",
        "10**15*-2",
        "max(1e15, 1e16)",
        "abs(-1e16)",
    ],
)
def test_magnitude_limit(expression: str) -> None:
    with pytest.raises(CalculatorError, match="out of range"):
        evaluate(expression)
    assert MAX_MAGNITUDE == 1e15


@pytest.mark.parametrize("expression", ["1/0", "1//0", "1%0", "1/(2-2)", "5/0.0", "1%-0.0"])
def test_division_by_zero_is_a_calculator_error(expression: str) -> None:
    with pytest.raises(CalculatorError, match="division by zero"):
        evaluate(expression)


@pytest.mark.parametrize(
    ("expression", "message"),
    [
        ("0**-1", "could not compute"),  # ZeroDivisionError from pow
        ("1e15**64", "could not compute"),  # OverflowError
        ("sqrt(-1)", "could not compute"),  # math domain error
        ("min(5)", "could not compute"),  # TypeError: one argument is not iterable
        ("(-8)**(1/3)", "not a real number"),  # complex result
    ],
)
def test_errors_inside_arithmetic_are_calculator_errors(expression: str, message: str) -> None:
    with pytest.raises(CalculatorError, match=message):
        evaluate(expression)


def test_bounded_rejects_non_finite_and_non_numbers() -> None:
    assert safe_math._bounded(3) == 3
    for bad in (math.inf, -math.inf, math.nan):
        with pytest.raises(CalculatorError, match="not finite"):
            safe_math._bounded(bad)
    for bad in (True, "1", 1j, None):
        with pytest.raises(CalculatorError, match="not a real number"):
            safe_math._bounded(bad)


def test_calculator_error_is_a_value_error() -> None:
    assert issubclass(CalculatorError, ValueError)


@settings(max_examples=80, deadline=None)
@given(st.integers(-(10**6), 10**6), st.integers(-(10**6), 10**6), st.sampled_from(["+", "-", "*"]))
def test_integer_arithmetic_matches_python(a: int, b: int, op: str) -> None:
    expected = {"+": a + b, "-": a - b, "*": a * b}[op]
    assert evaluate(f"({a}) {op} ({b})") == float(expected)


@settings(max_examples=150, deadline=None)
@given(st.text(max_size=60))
def test_arbitrary_text_never_raises_anything_else(text: str) -> None:
    try:
        value = evaluate(text)
    except CalculatorError:
        return
    assert math.isfinite(value) and abs(value) <= MAX_MAGNITUDE
