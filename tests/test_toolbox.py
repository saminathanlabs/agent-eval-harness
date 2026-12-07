"""Sandboxed ops tools, the BFCL stub executor and deterministic fault injection."""

from __future__ import annotations

from typing import Any

import pytest

from agent_eval_harness.schema import SchemaError
from agent_eval_harness.toolbox import (
    BFCL_STUB_RESULT,
    ERROR_INVALID_ARGUMENTS,
    ERROR_NOT_ALLOWED,
    ERROR_NOT_FOUND,
    ERROR_TRANSIENT,
    ERROR_UNKNOWN_TOOL,
    OPS_TOOLS,
    READ_TOOLS,
    TRANSIENT_MESSAGE,
    WRITE_TOOLS,
    Toolbox,
    canonical,
    load_world,
)
from agent_eval_harness.types import ToolSpec


def _box(seed: int = 1, fault_rate: float = 0.0, **kw: Any) -> Toolbox:
    return Toolbox(tools=dict(OPS_TOOLS), seed=seed, fault_rate=fault_rate, **kw)


def test_specs_and_tool_sets() -> None:
    box = _box()
    assert [s.name for s in box.specs()] == list(OPS_TOOLS)
    assert READ_TOOLS.isdisjoint(WRITE_TOOLS)
    assert READ_TOOLS | WRITE_TOOLS | {"calculator", "submit_answer"} == set(OPS_TOOLS)


def test_constructor_validation() -> None:
    with pytest.raises(ValueError, match="fault_rate"):
        _box(fault_rate=1.0)
    with pytest.raises(ValueError, match="fault_rate"):
        _box(fault_rate=-0.1)
    with pytest.raises(ValueError, match="unknown executor"):
        _box(executor="shell")
    bad = ToolSpec("bad", "", {"type": "object", "properties": {"x": {"type": "blob"}}})
    with pytest.raises(SchemaError, match="tool bad"):
        Toolbox(tools={"bad": bad}, seed=1)


def test_unknown_tool_bad_arguments_and_missing_handler() -> None:
    box = _box()
    out = box.execute("get_product_v2", {"sku": "AP-1001"})
    assert out.is_error and out.error_kind == ERROR_UNKNOWN_TOOL
    out = box.execute("x" * 500, {})
    assert len(out.content["error"]) < 100
    for args in ("AP-1001", ["AP-1001"], None):
        out = box.execute("get_product", args)
        assert out.is_error and out.error_kind == ERROR_INVALID_ARGUMENTS
    out = box.execute("get_product", {"sku": 7})
    assert out.error_kind == ERROR_INVALID_ARGUMENTS and out.content["details"]
    out = box.execute("get_product", {"sku": "AP-1001", "extra": 1})
    assert out.error_kind == ERROR_INVALID_ARGUMENTS
    out = box.execute("get_product", {"sku": "A" * 201})
    assert out.error_kind == ERROR_INVALID_ARGUMENTS
    spec = ToolSpec("custom", "", {"type": "object", "properties": {}})
    custom = Toolbox(tools={"custom": spec}, seed=1)
    out = custom.execute("custom", {})
    assert out.is_error and out.error_kind == ERROR_UNKNOWN_TOOL
    assert "no handler" in out.content["error"]


def test_bfcl_executor_returns_the_stub() -> None:
    spec = ToolSpec("math-factorial", "", {"type": "object",
                                           "properties": {"n": {"type": "integer"}},
                                           "required": ["n"]})
    box = Toolbox(tools={spec.name: spec}, seed=1, executor="bfcl")
    out = box.execute("math-factorial", {"n": 5})
    assert not out.is_error and out.content == BFCL_STUB_RESULT
    out.content["status"] = "changed"
    assert box.execute("math-factorial", {"n": 5}).content == BFCL_STUB_RESULT
    assert box.execute("math-factorial", {"n": "5"}).error_kind == ERROR_INVALID_ARGUMENTS


def test_products() -> None:
    box = _box()
    out = box.execute("get_product", {"sku": " ap-1003 "})
    assert out.content["name"] == "Ceramic Brake Pad Kit" and out.content["price_usd"] == 129.99
    assert set(out.content) == {"sku", "name", "category", "price_usd", "stock", "weight_kg"}
    assert "note" in box.execute("get_product", {"sku": "AP-1016"}).content
    missing = box.execute("get_product", {"sku": "AP-2001"})
    assert missing.is_error and missing.error_kind == ERROR_NOT_FOUND
    tires = box.execute("search_products", {"query": "tire", "category": "tires"}).content
    assert {p["sku"] for p in tires["results"]} == {"AP-1004", "AP-1005", "AP-1006"}
    assert tires["count"] == 3
    aero = box.execute("search_products", {"query": "", "category": "Aero"}).content
    assert {p["sku"] for p in aero["results"]} == {"AP-1001", "AP-1013", "AP-1014"}
    soft = box.execute("search_products", {"query": "slick tire soft"}).content
    assert [p["sku"] for p in soft["results"]] == ["AP-1004"]
    by_category_word = box.execute("search_products", {"query": "safety"}).content
    assert by_category_word["count"] == 3
    none = box.execute("search_products", {"query": "spaceship"}).content
    assert none == {"results": [], "count": 0}


def test_customers_and_orders() -> None:
    box = _box()
    found = box.execute("find_customer", {"name": "  ava   CHEN "}).content
    assert found == {"customer_id": "C-201", "name": "Ava Chen"}
    assert box.execute("find_customer", {"name": "Liam Novak"}).error_kind == ERROR_NOT_FOUND
    assert box.execute("get_customer", {"customer_id": "c-202"}).content["city"] == "Leeds"
    assert box.execute("get_customer", {"customer_id": "C-999"}).error_kind == ERROR_NOT_FOUND
    orders = box.execute("list_orders", {"customer_id": "C-201"}).content["orders"]
    assert orders == [{"order_id": "O-1001", "status": "shipped"},
                      {"order_id": "O-1003", "status": "delivered"}]
    assert box.execute("list_orders", {"customer_id": "C-999"}).error_kind == ERROR_NOT_FOUND
    order = box.execute("get_order", {"order_id": "o-1002"}).content
    assert order["status"] == "processing" and order["customer_id"] == "C-202"
    assert set(order) == {"order_id", "customer_id", "items", "placed_on", "ship_to_city",
                          "status"}
    assert box.execute("get_order", {"order_id": "O-9999"}).error_kind == ERROR_NOT_FOUND


def test_browse() -> None:
    box = _box()
    home = box.execute("browse", {"path": ""}).content
    assert home["path"] == "/" and home["links"]
    assert box.execute("browse", {"path": "news/"}).content["path"] == "/news"
    assert box.execute("browse", {"path": "/team/engineers/"}).content["title"] == "Engineers"
    assert box.execute("browse", {"path": "/nope"}).error_kind == ERROR_NOT_FOUND


def test_calculator() -> None:
    box = _box()
    assert box.execute("calculator", {"expression": "4*10.40"}).content == {"result": 41.6}
    assert box.execute("calculator", {"expression": "1/3"}).content == {"result": 0.333333}
    for expression in ("__import__('os')", "1/0", "9**9**9", "abc"):
        out = box.execute("calculator", {"expression": expression})
        assert out.is_error and out.error_kind == ERROR_INVALID_ARGUMENTS


def test_cancel_order_logs_a_change_and_never_mutates_the_world() -> None:
    world_before = canonical(load_world().orders)
    box = _box()
    out = box.execute("cancel_order", {"order_id": "o-1008", "reason": "asked"})
    assert out.content == {"order_id": "O-1008", "status": "cancelled"}
    assert box.changes == [{"op": "cancel_order", "order_id": "O-1008"}]
    assert box.execute("get_order", {"order_id": "O-1008"}).content["status"] == "cancelled"
    statuses = box.execute("list_orders", {"customer_id": "C-207"}).content["orders"]
    assert statuses == [{"order_id": "O-1008", "status": "cancelled"}]
    again = box.execute("cancel_order", {"order_id": "O-1008", "reason": "again"})
    assert again.error_kind == ERROR_NOT_ALLOWED and "cancelled" in again.content["error"]
    shipped = box.execute("cancel_order", {"order_id": "O-1001", "reason": "x"})
    assert shipped.error_kind == ERROR_NOT_ALLOWED
    assert box.execute("cancel_order", {"order_id": "O-9", "reason": "x"}).error_kind == \
        ERROR_NOT_FOUND
    assert box.execute("cancel_order", {"order_id": "O-1006", "reason": "x"}).content[
        "status"] == "cancelled"
    assert len(box.changes) == 2
    assert canonical(load_world().orders) == world_before
    assert _box().execute("get_order", {"order_id": "O-1008"}).content["status"] == "processing"


def test_request_return() -> None:
    box = _box()
    out = box.execute("request_return", {"order_id": "O-1003", "sku": "ap-1010", "quantity": 1})
    assert out.content == {"return_id": "R-1003-1010", "op": "request_return",
                           "order_id": "O-1003", "sku": "AP-1010", "quantity": 1}
    assert box.changes == [{"op": "request_return", "order_id": "O-1003", "sku": "AP-1010",
                            "quantity": 1}]
    too_many = box.execute("request_return", {"order_id": "O-1003", "sku": "AP-1010",
                                              "quantity": 2})
    assert too_many.error_kind == ERROR_NOT_ALLOWED
    wrong_item = box.execute("request_return", {"order_id": "O-1003", "sku": "AP-1001",
                                                "quantity": 1})
    assert wrong_item.error_kind == ERROR_NOT_ALLOWED
    not_delivered = box.execute("request_return", {"order_id": "O-1002", "sku": "AP-1004",
                                                   "quantity": 1})
    assert not_delivered.error_kind == ERROR_NOT_ALLOWED
    assert box.execute("request_return", {"order_id": "O-9", "sku": "AP-1", "quantity": 1}
                       ).error_kind == ERROR_NOT_FOUND
    zero = box.execute("request_return", {"order_id": "O-1003", "sku": "AP-1010", "quantity": 0})
    assert zero.error_kind == ERROR_INVALID_ARGUMENTS
    assert len(box.changes) == 1


# Fault injection -------------------------------------------------------------------------

def _first_faulting_sku(seed: int, rate: float) -> str:
    for n in range(1000, 1100):
        box = _box(seed=seed, fault_rate=rate)
        if box.execute("get_product", {"sku": f"AP-{n}"}).error_kind == ERROR_TRANSIENT:
            return f"AP-{n}"
    raise AssertionError("no fault in 100 tries")


def test_a_retry_with_the_same_arguments_always_succeeds() -> None:
    sku = _first_faulting_sku(seed=11, rate=0.5)
    box = _box(seed=11, fault_rate=0.5)
    first = box.execute("get_product", {"sku": sku})
    assert first.is_error and first.error_kind == ERROR_TRANSIENT
    assert first.content == {"error": TRANSIENT_MESSAGE}
    second = box.execute("get_product", {"sku": sku})
    assert second.error_kind != ERROR_TRANSIENT


def test_faults_are_deterministic_per_seed() -> None:
    def pattern(seed: int) -> list[bool]:
        box = _box(seed=seed, fault_rate=0.3)
        return [box.execute("browse", {"path": f"/p{i}"}).error_kind == ERROR_TRANSIENT
                for i in range(200)]

    assert pattern(5) == pattern(5)
    assert pattern(5) != pattern(6)
    rate = sum(pattern(5)) / 200
    assert 0.18 < rate < 0.42


def test_writes_calculator_and_zero_rate_never_fault() -> None:
    box = _box(seed=3, fault_rate=0.99)
    assert box.execute("cancel_order", {"order_id": "O-1008", "reason": "x"}).error_kind is None
    assert box.execute("calculator", {"expression": "1+1"}).error_kind is None
    calm = _box(seed=3, fault_rate=0.0)
    assert all(calm.execute("browse", {"path": f"/p{i}"}).error_kind != ERROR_TRANSIENT
               for i in range(50))


def test_invalid_arguments_are_rejected_before_a_fault() -> None:
    box = _box(seed=3, fault_rate=0.99)
    assert box.execute("get_product", {}).error_kind == ERROR_INVALID_ARGUMENTS


def test_canonical_is_order_independent() -> None:
    assert canonical({"b": 1, "a": [1, "é"]}) == canonical({"a": [1, "é"], "b": 1})
    assert canonical({"a": "é"}) == '{"a":"é"}'
