"""The fail-closed JSON Schema subset used to validate tool arguments."""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from agent_eval_harness.schema import SchemaError, compile_schema, validate
from agent_eval_harness.suites import load_suite

OBJ = {
    "type": "object",
    "properties": {
        "name": {"type": "string", "minLength": 1, "maxLength": 5, "description": "who"},
        "n": {"type": "integer", "minimum": 1, "maximum": 10},
        "x": {"type": "number"},
        "flag": {"type": "boolean"},
        "tags": {
            "type": "array",
            "items": {"type": "string", "enum": ["a", "b"]},
            "minItems": 1,
            "maxItems": 2,
        },
        "inner": {"type": "object", "properties": {"k": {"type": "null"}}},
        "either": {"type": ["string", "integer"]},
    },
    "required": ["name"],
    "additionalProperties": False,
}


def _errors(value: Any, schema: Any = OBJ) -> list[str]:
    return validate(value, compile_schema(schema))


def test_valid_value() -> None:
    value = {
        "name": "ab",
        "n": 3,
        "x": 1.5,
        "flag": False,
        "tags": ["a"],
        "inner": {"k": None},
        "either": 4,
    }
    assert _errors(value) == []
    assert _errors({"name": "ab", "either": "s"}) == []


@pytest.mark.parametrize(
    ("value", "fragment"),
    [
        ([], "expected object, got list"),
        ({}, "missing required property 'name'"),
        ({"name": "ab", "zzz": 1}, "unexpected property 'zzz'"),
        ({"name": ""}, "shorter than 1"),
        ({"name": "abcdef"}, "longer than 5"),
        ({"name": "a", "n": 0}, "below minimum 1"),
        ({"name": "a", "n": 11}, "above maximum 10"),
        ({"name": "a", "n": 2.5}, "$.n: expected integer, got float"),
        ({"name": "a", "n": True}, "$.n: expected integer, got bool"),
        ({"name": "a", "x": True}, "$.x: expected number, got bool"),
        ({"name": "a", "x": float("nan")}, "$.x: expected number"),
        ({"name": "a", "x": float("inf")}, "$.x: expected number"),
        ({"name": "a", "x": "1"}, "$.x: expected number, got str"),
        ({"name": "a", "flag": 1}, "$.flag: expected boolean"),
        ({"name": "a", "tags": []}, "fewer than 1 items"),
        ({"name": "a", "tags": ["a", "b", "a"]}, "more than 2 items"),
        ({"name": "a", "tags": ["c"]}, "$.tags[0]: value is not one of the allowed values"),
        ({"name": "a", "tags": [1]}, "$.tags[0]: expected string"),
        ({"name": "a", "inner": {"k": 0}}, "$.inner.k: expected null"),
        ({"name": "a", "either": 1.5}, "expected string/integer, got float"),
    ],
)
def test_invalid_values(value: Any, fragment: str) -> None:
    errors = _errors(value)
    assert errors and any(fragment in e for e in errors), errors


def test_number_accepts_int_and_float() -> None:
    assert _errors({"name": "a", "x": 3}) == []
    assert _errors({"name": "a", "x": -0.5}) == []


def test_additional_properties_allowed_by_default() -> None:
    assert _errors({"a": 1}, {"type": "object"}) == []
    assert _errors({"a": 1}, {"type": "object", "additionalProperties": True}) == []


def test_untyped_schema_accepts_anything_but_checks_keywords() -> None:
    assert _errors("x", {}) == []
    assert _errors(5, {"minimum": 1}) == []
    assert _errors(0, {"minimum": 1}) == ["$: below minimum 1"]
    assert _errors("q", {"enum": ["a"]}) == ["$: value is not one of the allowed values"]


@pytest.mark.parametrize(
    ("schema", "fragment"),
    [
        ([], "schema must be an object"),
        ({"type": "object", "pattern": "x"}, "unsupported keywords ['pattern']"),
        ({"type": "object", "oneOf": []}, "unsupported keywords"),
        ({"type": "blob"}, "unsupported type 'blob'"),
        ({"type": 3}, "type must be a string"),
        ({"type": "dict"}, "unsupported type 'dict'"),
        ({"type": "object", "properties": []}, "properties: must be an object"),
        ({"type": "object", "properties": {"a": {"type": "x"}}}, "$.a: unsupported type"),
        ({"type": "object", "required": "a"}, "required: must be a list of strings"),
        ({"type": "object", "required": [1]}, "required: must be a list of strings"),
        ({"type": "array", "items": {"format": "x"}}, "$[]: unsupported keywords"),
        ({"enum": "a"}, "enum: must be a list"),
        ({"type": "object", "additionalProperties": {"type": "string"}}, "only true or false"),
        ({"minimum": "1"}, "minimum: must be a number"),
        ({"maximum": True}, "maximum: must be a number"),
        ({"maxLength": -1}, "maxLength: must be a non-negative integer"),
        ({"minItems": 1.5}, "minItems: must be a non-negative integer"),
        ({"type": "object", "optional": True}, "unsupported keywords ['optional']"),
    ],
)
def test_bad_schemas_are_refused(schema: Any, fragment: str) -> None:
    with pytest.raises(SchemaError) as info:
        compile_schema(schema)
    assert fragment in str(info.value)


def test_unknown_dialect() -> None:
    with pytest.raises(SchemaError, match="dialect"):
        compile_schema({}, dialect="openapi")


def test_compile_drops_annotations_only() -> None:
    compiled = compile_schema(
        {"type": "string", "description": "d", "title": "t", "default": "x", "maxLength": 3}
    )
    assert compiled == {"type": "string", "maxLength": 3}


def test_bfcl_dialect() -> None:
    schema = {
        "type": "dict",
        "properties": {
            "f": {"type": "float", "optional": True},
            "t": {"type": "tuple", "items": {"type": "integer"}},
            "a": {"type": "any"},
            "m": {"type": ["float", "any"]},
        },
        "required": ["f"],
    }
    compiled = compile_schema(schema, dialect="bfcl")
    assert compiled["type"] == "object"
    assert compiled["properties"]["f"] == {"type": "number"}
    assert compiled["properties"]["t"] == {"type": "array", "items": {"type": "integer"}}
    assert compiled["properties"]["a"] == {}
    assert compiled["properties"]["m"] == {}
    assert validate({"f": 1.5, "t": [1], "a": {"x": 1}}, compiled) == []
    assert validate({"t": [1]}, compiled) == ["$: missing required property 'f'"]
    with pytest.raises(SchemaError, match="unsupported BFCL type"):
        compile_schema({"type": "set"}, dialect="bfcl")


def test_type_list_mapped_in_json_dialect() -> None:
    compiled = compile_schema({"type": ["integer", "null"]})
    assert compiled["type"] == ["integer", "null"]
    assert validate(None, compiled) == [] and validate(3, compiled) == []
    assert validate("3", compiled) == ["$: expected integer/null, got str"]


def test_validate_refuses_an_uncompiled_unknown_type() -> None:
    with pytest.raises(SchemaError, match="unsupported type"):
        validate(1, {"type": "blob"})


def test_every_bundled_tool_schema_compiles() -> None:
    for name in ("ops", "bfcl"):
        for task in load_suite(name).tasks:
            for tool in task.tools:
                compile_schema(tool.parameters)


def test_every_bfcl_gold_argument_set_is_valid() -> None:
    for task in load_suite("bfcl").tasks:
        compiled = compile_schema(task.tools[0].parameters)
        args = task.solution["steps"][0]["args"]
        assert validate(args, compiled) == [], task.id


json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats(allow_nan=True) | st.text(max_size=8),
    lambda inner: (
        st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=4), inner, max_size=3)
    ),
    max_leaves=10,
)


@given(json_values)
def test_validate_never_raises_on_arbitrary_values(value: Any) -> None:
    errors = validate(value, compile_schema(OBJ))
    assert isinstance(errors, list)
    assert all(isinstance(e, str) for e in errors)
