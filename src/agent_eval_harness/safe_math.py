"""Bounded arithmetic for the calculator tool.

Agents send arbitrary strings, so this never calls ``eval``. It parses the
expression with ``ast`` and walks an allow-list of node types. Every
intermediate value is checked: it must be a finite real number with a bounded
magnitude, so a hostile expression cannot exhaust CPU or memory, produce a
complex number or crash the harness.
"""

from __future__ import annotations

import ast
import math
import operator
from collections.abc import Callable
from typing import Any

MAX_EXPRESSION_LENGTH = 200
MAX_NODES = 64
MAX_EXPONENT = 64
MAX_MAGNITUDE = 1e15
MAX_ROUND_DIGITS = 12

_BIN_OPS: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS: dict[type[ast.unaryop], Callable[[Any], Any]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def _round(value: float, ndigits: float = 0) -> float:
    if not float(ndigits).is_integer() or not 0 <= ndigits <= MAX_ROUND_DIGITS:
        raise CalculatorError(f"round digits must be an integer from 0 to {MAX_ROUND_DIGITS}")
    return float(round(value, int(ndigits)))


_FUNCS: dict[str, Callable[..., Any]] = {
    "abs": abs,
    "round": _round,
    "min": min,
    "max": max,
    "sqrt": math.sqrt,
}


class CalculatorError(ValueError):
    """Raised for any expression the calculator refuses or cannot compute."""


def _bounded(value: Any) -> float | int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CalculatorError("result is not a real number")
    if isinstance(value, float) and not math.isfinite(value):
        raise CalculatorError("result is not finite")
    if abs(value) > MAX_MAGNITUDE:
        raise CalculatorError("result out of range")
    return value


def evaluate(expression: str) -> float:
    """Evaluate an arithmetic expression and return a float, or raise ``CalculatorError``."""
    if not isinstance(expression, str):
        raise CalculatorError("expression must be a string")
    if len(expression) > MAX_EXPRESSION_LENGTH:
        raise CalculatorError(f"expression longer than {MAX_EXPRESSION_LENGTH} characters")
    try:
        # strip(): eval mode refuses a leading indent, which a model often sends.
        tree = ast.parse(expression.strip().replace("^", "**"), mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        raise CalculatorError("could not parse expression") from None
    if sum(1 for _ in ast.walk(tree)) > MAX_NODES:
        raise CalculatorError("expression too complex")
    try:
        return float(_eval(tree.body))
    except CalculatorError:
        raise
    except (ArithmeticError, ValueError, TypeError, RecursionError):
        raise CalculatorError("could not compute expression") from None


def _eval(node: ast.AST) -> float | int:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
            raise CalculatorError("only numbers are allowed")
        return _bounded(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise CalculatorError("exponent too large")
        if isinstance(node.op, (ast.Div, ast.FloorDiv, ast.Mod)) and right == 0:
            raise CalculatorError("division by zero")
        return _bounded(_BIN_OPS[type(node.op)](left, right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _bounded(_UNARY_OPS[type(node.op)](_eval(node.operand)))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        func = _FUNCS.get(node.func.id)
        if func is None or node.keywords:
            raise CalculatorError("function is not allowed")
        if not 1 <= len(node.args) <= 8:
            raise CalculatorError("wrong number of arguments")
        args = [_eval(a) for a in node.args]
        return _bounded(func(*args))
    raise CalculatorError(f"unsupported syntax: {type(node).__name__}")
