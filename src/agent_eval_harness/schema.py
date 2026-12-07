"""A small, fail-closed JSON Schema subset for tool arguments.

Model output is untrusted input, so every tool call is validated before a tool
runs. The validator supports the subset that tool definitions use in practice
and refuses everything else at load time: an unknown type or keyword raises
``SchemaError`` instead of being silently ignored. ``bool`` never matches
``integer`` or ``number``.

BFCL (Berkeley Function Calling Leaderboard) schemas use Python-flavoured type
names. ``compile_schema(..., dialect="bfcl")`` maps them explicitly:
``dict`` to ``object``, ``float`` to ``number``, ``tuple`` to ``array`` and
``any`` to no type constraint.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

JSONSchema = dict[str, Any]


class SchemaError(ValueError):
    """A tool schema uses a type or keyword this validator does not support."""


def _is_integer(v: Any) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_number(v: Any) -> bool:
    if isinstance(v, bool):
        return False
    if isinstance(v, int):
        return True
    return isinstance(v, float) and math.isfinite(v)


_TYPE_CHECKS: dict[str, Callable[[Any], bool]] = {
    "string": lambda v: isinstance(v, str),
    "integer": _is_integer,
    "number": _is_number,
    "boolean": lambda v: isinstance(v, bool),
    "array": lambda v: isinstance(v, list),
    "object": lambda v: isinstance(v, dict),
    "null": lambda v: v is None,
}

_KEYWORDS = frozenset(
    {
        "type",
        "description",
        "title",
        "properties",
        "required",
        "additionalProperties",
        "items",
        "enum",
        "default",
        "minimum",
        "maximum",
        "minLength",
        "maxLength",
        "minItems",
        "maxItems",
    }
)
# Keywords that only BFCL uses. "optional" is informational there; requiredness
# comes from "required".
_BFCL_ONLY = frozenset({"optional"})
_BFCL_TYPES: dict[str, str | None] = {
    "dict": "object",
    "float": "number",
    "tuple": "array",
    "any": None,
    "string": "string",
    "integer": "integer",
    "number": "number",
    "boolean": "boolean",
    "array": "array",
    "object": "object",
}


def compile_schema(schema: Any, dialect: str = "json", path: str = "$") -> JSONSchema:
    """Check a schema and return a normalized copy. Raises ``SchemaError``."""
    if dialect not in {"json", "bfcl"}:
        raise SchemaError(f"unknown schema dialect {dialect!r}")
    if not isinstance(schema, dict):
        raise SchemaError(f"{path}: schema must be an object")
    allowed = _KEYWORDS | (_BFCL_ONLY if dialect == "bfcl" else frozenset())
    unknown = set(schema) - allowed
    if unknown:
        raise SchemaError(f"{path}: unsupported keywords {sorted(unknown)}")

    out: JSONSchema = {}
    for key, value in schema.items():
        if key in {"description", "title", "default", "optional"}:
            continue
        out[key] = value

    if "type" in schema:
        raw = schema["type"]
        names = raw if isinstance(raw, list) else [raw]
        mapped: list[str] = []
        for name in names:
            if not isinstance(name, str):
                raise SchemaError(f"{path}: type must be a string")
            if dialect == "bfcl":
                if name not in _BFCL_TYPES:
                    raise SchemaError(f"{path}: unsupported BFCL type {name!r}")
                target = _BFCL_TYPES[name]
                if target is None:
                    mapped = []
                    break
                mapped.append(target)
            else:
                if name not in _TYPE_CHECKS:
                    raise SchemaError(f"{path}: unsupported type {name!r}")
                mapped.append(name)
        if mapped:
            out["type"] = mapped[0] if len(mapped) == 1 else mapped
        else:
            out.pop("type", None)

    if "properties" in schema:
        props = schema["properties"]
        if not isinstance(props, dict):
            raise SchemaError(f"{path}.properties: must be an object")
        out["properties"] = {
            name: compile_schema(sub, dialect, f"{path}.{name}") for name, sub in props.items()
        }
    if "required" in schema:
        req = schema["required"]
        if not isinstance(req, list) or not all(isinstance(r, str) for r in req):
            raise SchemaError(f"{path}.required: must be a list of strings")
    if "items" in schema:
        out["items"] = compile_schema(schema["items"], dialect, f"{path}[]")
    if "enum" in schema and not isinstance(schema["enum"], list):
        raise SchemaError(f"{path}.enum: must be a list")
    if "additionalProperties" in schema and not isinstance(schema["additionalProperties"], bool):
        raise SchemaError(f"{path}.additionalProperties: only true or false is supported")
    for key in ("minimum", "maximum"):
        if key in schema and not _is_number(schema[key]):
            raise SchemaError(f"{path}.{key}: must be a number")
    for key in ("minLength", "maxLength", "minItems", "maxItems"):
        if key in schema and not (_is_integer(schema[key]) and schema[key] >= 0):
            raise SchemaError(f"{path}.{key}: must be a non-negative integer")
    return out


def validate(value: Any, schema: JSONSchema, path: str = "$") -> list[str]:
    """Validate ``value`` against a compiled schema. An empty list means valid."""
    errors: list[str] = []
    expected = schema.get("type")
    if expected is not None:
        names = expected if isinstance(expected, list) else [expected]
        for name in names:
            if name not in _TYPE_CHECKS:
                raise SchemaError(f"{path}: unsupported type {name!r}")
        if not any(_TYPE_CHECKS[name](value) for name in names):
            errors.append(f"{path}: expected {'/'.join(names)}, got {type(value).__name__}")
            return errors

    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: value is not one of the allowed values")
    if _is_number(value):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path}: below minimum {schema['minimum']}")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path}: above maximum {schema['maximum']}")
    if isinstance(value, str):
        if "minLength" in schema and len(value) < schema["minLength"]:
            errors.append(f"{path}: shorter than {schema['minLength']}")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            errors.append(f"{path}: longer than {schema['maxLength']}")

    if isinstance(value, dict):
        props: JSONSchema = schema.get("properties", {})
        for name in schema.get("required", []):
            if name not in value:
                errors.append(f"{path}: missing required property '{name}'")
        if schema.get("additionalProperties") is False:
            for name in value:
                if name not in props:
                    errors.append(f"{path}: unexpected property '{name}'")
        for name, sub in props.items():
            if name in value:
                errors.extend(validate(value[name], sub, f"{path}.{name}"))

    if isinstance(value, list):
        if "minItems" in schema and len(value) < schema["minItems"]:
            errors.append(f"{path}: fewer than {schema['minItems']} items")
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            errors.append(f"{path}: more than {schema['maxItems']} items")
        if isinstance(schema.get("items"), dict):
            for i, item in enumerate(value):
                errors.extend(validate(item, schema["items"], f"{path}[{i}]"))

    return errors
