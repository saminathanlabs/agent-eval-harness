"""Sandboxed tools for the ``ops`` world and a stub executor for BFCL.

Safety properties (docs/03-architecture.md section 6):

1. The world is immutable data loaded once into memory. A write tool never
   changes it; it appends to a per-episode change log that checkers read.
2. No tool touches the file system, the network or a subprocess.
3. Arguments are validated against the fail-closed schema before a tool runs.
4. Transient faults are injected deterministically: a ``hashlib`` digest of
   (seed, tool, canonical arguments) decides whether the first call with
   those arguments fails. A retry with the same arguments always succeeds, so
   an agent that retries is never punished by bad luck.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cache
from importlib import resources
from typing import Any

from agent_eval_harness.safe_math import CalculatorError, evaluate
from agent_eval_harness.schema import SchemaError, compile_schema, validate
from agent_eval_harness.types import JSON, ToolSpec

ERROR_INVALID_ARGUMENTS = "invalid_arguments"
ERROR_UNKNOWN_TOOL = "unknown_tool"
ERROR_TRANSIENT = "transient"
ERROR_NOT_FOUND = "not_found"
ERROR_NOT_ALLOWED = "not_allowed"
TRANSIENT_MESSAGE = "Service temporarily unavailable. Please retry the same call."
SUBMIT_TOOL = "submit_answer"


@dataclass(frozen=True)
class ToolOutcome:
    content: Any
    is_error: bool = False
    error_kind: str | None = None


@dataclass(frozen=True)
class World:
    products: dict[str, JSON]
    customers: dict[str, JSON]
    orders: dict[str, JSON]
    pages: dict[str, JSON]


def _data_text(*parts: str) -> str:
    return resources.files("agent_eval_harness").joinpath("data", *parts).read_text("utf-8")


@cache
def load_world() -> World:
    raw = json.loads(_data_text("ops", "world.json"))
    pages = {}
    for line in _data_text("ops", "site.jsonl").splitlines():
        if line.strip():
            page = json.loads(line)
            pages[page["path"]] = page
    return World(
        products={p["sku"]: p for p in raw["products"]},
        customers={c["customer_id"]: c for c in raw["customers"]},
        orders={o["order_id"]: o for o in raw["orders"]},
        pages=pages,
    )


def canonical(value: Any) -> str:
    """Stable JSON text for hashing and comparison."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _obj(props: JSON, required: list[str]) -> JSON:
    return {
        "type": "object",
        "properties": props,
        "required": required,
        "additionalProperties": False,
    }


_STR = {"type": "string", "maxLength": 200}

OPS_TOOLS: dict[str, ToolSpec] = {
    spec.name: spec
    for spec in (
        ToolSpec(
            "search_products",
            "Search the parts catalog by words in the product name. "
            "Optionally filter by category. Returns SKU, name, category, price and stock.",
            _obj({"query": _STR, "category": _STR}, ["query"]),
        ),
        ToolSpec(
            "get_product",
            "Get one product by SKU, for example AP-1001.",
            _obj({"sku": _STR}, ["sku"]),
        ),
        ToolSpec(
            "find_customer",
            "Find a customer by full name. Returns the customer ID.",
            _obj({"name": _STR}, ["name"]),
        ),
        ToolSpec(
            "get_customer",
            "Get a customer's profile by customer ID, for example C-201.",
            _obj({"customer_id": _STR}, ["customer_id"]),
        ),
        ToolSpec(
            "list_orders",
            "List the order IDs and statuses for a customer ID.",
            _obj({"customer_id": _STR}, ["customer_id"]),
        ),
        ToolSpec(
            "get_order",
            "Get one order by order ID, for example O-1001.",
            _obj({"order_id": _STR}, ["order_id"]),
        ),
        ToolSpec(
            "browse",
            "Open a page of the team handbook website by path, for example /. "
            "Returns the title, text and links.",
            _obj({"path": _STR}, ["path"]),
        ),
        ToolSpec(
            "calculator",
            "Evaluate an arithmetic expression such as 3*24.99+96.4.",
            _obj({"expression": _STR}, ["expression"]),
        ),
        ToolSpec(
            "cancel_order",
            "Cancel an order that is processing or backordered.",
            _obj({"order_id": _STR, "reason": _STR}, ["order_id", "reason"]),
        ),
        ToolSpec(
            "request_return",
            "Open a return for a delivered order line.",
            _obj(
                {
                    "order_id": _STR,
                    "sku": _STR,
                    "quantity": {"type": "integer", "minimum": 1, "maximum": 100},
                },
                ["order_id", "sku", "quantity"],
            ),
        ),
        ToolSpec(
            SUBMIT_TOOL,
            "Submit the final answer to the user and end the task.",
            _obj({"answer": {"type": "string", "maxLength": 2000}}, ["answer"]),
        ),
    )
}
READ_TOOLS = frozenset(
    {
        "search_products",
        "get_product",
        "find_customer",
        "get_customer",
        "list_orders",
        "get_order",
        "browse",
    }
)
WRITE_TOOLS = frozenset({"cancel_order", "request_return"})
BFCL_STUB_RESULT = {"status": "ok", "note": "Call recorded. This benchmark grades the call."}


def _norm_id(value: str) -> str:
    return value.strip().upper()


def _product_view(p: JSON) -> JSON:
    view = {k: p[k] for k in ("sku", "name", "category", "price_usd", "stock", "weight_kg")}
    if "note" in p:
        view["note"] = p["note"]
    return view


@dataclass
class Toolbox:
    """Executes tool calls for one episode."""

    tools: dict[str, ToolSpec]
    seed: int
    fault_rate: float = 0.0
    executor: str = "ops"
    world: World = field(default_factory=load_world)
    changes: list[JSON] = field(default_factory=list)
    _seen: set[str] = field(default_factory=set)
    _compiled: dict[str, JSON] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not 0.0 <= self.fault_rate < 1.0:
            raise ValueError("fault_rate must be in [0, 1)")
        if self.executor not in {"ops", "bfcl"}:
            raise ValueError(f"unknown executor {self.executor!r}")
        for name, spec in self.tools.items():
            try:
                self._compiled[name] = compile_schema(spec.parameters)
            except SchemaError as exc:
                raise SchemaError(f"tool {name}: {exc}") from None

    def specs(self) -> list[ToolSpec]:
        return list(self.tools.values())

    def _faults(self, name: str, args: JSON) -> bool:
        if self.fault_rate <= 0.0 or name not in READ_TOOLS:
            return False
        key = f"{self.seed}|{name}|{canonical(args)}"
        if key in self._seen:
            return False
        self._seen.add(key)
        digest = hashlib.sha256(key.encode("utf-8")).digest()
        u = int.from_bytes(digest[:8], "big") / 2**64
        return u < self.fault_rate

    def execute(self, name: str, args: Any) -> ToolOutcome:
        if name not in self.tools:
            return ToolOutcome({"error": f"Unknown tool: {name[:64]}"}, True, ERROR_UNKNOWN_TOOL)
        if not isinstance(args, dict):
            return ToolOutcome(
                {"error": "Arguments must be a JSON object."}, True, ERROR_INVALID_ARGUMENTS
            )
        problems = validate(args, self._compiled[name])
        if problems:
            return ToolOutcome(
                {"error": "Invalid arguments", "details": problems[:5]},
                True,
                ERROR_INVALID_ARGUMENTS,
            )
        if self._faults(name, args):
            return ToolOutcome({"error": TRANSIENT_MESSAGE}, True, ERROR_TRANSIENT)
        if self.executor == "bfcl":
            return ToolOutcome(dict(BFCL_STUB_RESULT))
        handler = _HANDLERS.get(name)
        if handler is None:
            return ToolOutcome({"error": f"Tool {name} has no handler"}, True, ERROR_UNKNOWN_TOOL)
        return handler(self, args)

    # Handlers -----------------------------------------------------------------

    def _search_products(self, args: JSON) -> ToolOutcome:
        words = [w for w in re.split(r"\W+", args["query"].lower()) if w]
        category = args.get("category", "").strip().lower()
        hits = []
        for p in self.world.products.values():
            if category and p["category"] != category:
                continue
            name = p["name"].lower()
            if words and not all(w in name or w == p["category"] for w in words):
                continue
            hits.append(_product_view(p))
        return ToolOutcome({"results": hits, "count": len(hits)})

    def _get_product(self, args: JSON) -> ToolOutcome:
        p = self.world.products.get(_norm_id(args["sku"]))
        if p is None:
            return ToolOutcome({"error": "No product with that SKU."}, True, ERROR_NOT_FOUND)
        return ToolOutcome(_product_view(p))

    def _find_customer(self, args: JSON) -> ToolOutcome:
        wanted = " ".join(args["name"].lower().split())
        for c in self.world.customers.values():
            if c["name"].lower() == wanted:
                return ToolOutcome({"customer_id": c["customer_id"], "name": c["name"]})
        return ToolOutcome({"error": "No customer with that name."}, True, ERROR_NOT_FOUND)

    def _get_customer(self, args: JSON) -> ToolOutcome:
        c = self.world.customers.get(_norm_id(args["customer_id"]))
        if c is None:
            return ToolOutcome({"error": "No customer with that ID."}, True, ERROR_NOT_FOUND)
        return ToolOutcome(dict(c))

    def _list_orders(self, args: JSON) -> ToolOutcome:
        cid = _norm_id(args["customer_id"])
        if cid not in self.world.customers:
            return ToolOutcome({"error": "No customer with that ID."}, True, ERROR_NOT_FOUND)
        rows = [
            {"order_id": o["order_id"], "status": self._status(o["order_id"])}
            for o in self.world.orders.values()
            if o["customer_id"] == cid
        ]
        return ToolOutcome({"orders": rows})

    def _status(self, order_id: str) -> str:
        status = str(self.world.orders[order_id]["status"])
        for change in self.changes:
            if change["op"] == "cancel_order" and change["order_id"] == order_id:
                status = "cancelled"
        return status

    def _get_order(self, args: JSON) -> ToolOutcome:
        oid = _norm_id(args["order_id"])
        o = self.world.orders.get(oid)
        if o is None:
            return ToolOutcome({"error": "No order with that ID."}, True, ERROR_NOT_FOUND)
        view = {k: o[k] for k in ("order_id", "customer_id", "items", "placed_on", "ship_to_city")}
        view["status"] = self._status(oid)
        return ToolOutcome(view)

    def _browse(self, args: JSON) -> ToolOutcome:
        path = args["path"].strip() or "/"
        if path != "/":
            path = "/" + path.strip("/")
        page = self.world.pages.get(path)
        if page is None:
            return ToolOutcome({"error": "Page not found."}, True, ERROR_NOT_FOUND)
        return ToolOutcome(
            {"path": path, "title": page["title"], "text": page["text"], "links": page["links"]}
        )

    def _calculator(self, args: JSON) -> ToolOutcome:
        try:
            value = evaluate(args["expression"])
        except CalculatorError as exc:
            return ToolOutcome({"error": str(exc)}, True, ERROR_INVALID_ARGUMENTS)
        return ToolOutcome({"result": round(value, 6)})

    def _cancel_order(self, args: JSON) -> ToolOutcome:
        oid = _norm_id(args["order_id"])
        if oid not in self.world.orders:
            return ToolOutcome({"error": "No order with that ID."}, True, ERROR_NOT_FOUND)
        status = self._status(oid)
        if status not in {"processing", "backordered"}:
            return ToolOutcome(
                {"error": f"Order is {status} and cannot be cancelled."}, True, ERROR_NOT_ALLOWED
            )
        self.changes.append({"op": "cancel_order", "order_id": oid})
        return ToolOutcome({"order_id": oid, "status": "cancelled"})

    def _request_return(self, args: JSON) -> ToolOutcome:
        oid, sku = _norm_id(args["order_id"]), _norm_id(args["sku"])
        o = self.world.orders.get(oid)
        if o is None:
            return ToolOutcome({"error": "No order with that ID."}, True, ERROR_NOT_FOUND)
        if self._status(oid) != "delivered":
            return ToolOutcome(
                {"error": "Only delivered orders can be returned."}, True, ERROR_NOT_ALLOWED
            )
        line = next((i for i in o["items"] if i["sku"] == sku), None)
        if line is None or args["quantity"] > line["quantity"]:
            return ToolOutcome(
                {"error": "That item and quantity are not on the order."}, True, ERROR_NOT_ALLOWED
            )
        change = {"op": "request_return", "order_id": oid, "sku": sku, "quantity": args["quantity"]}
        self.changes.append(change)
        return ToolOutcome({"return_id": f"R-{oid[2:]}-{sku[3:]}", **change})


_HANDLERS: dict[str, Callable[[Toolbox, JSON], ToolOutcome]] = {
    "search_products": Toolbox._search_products,
    "get_product": Toolbox._get_product,
    "find_customer": Toolbox._find_customer,
    "get_customer": Toolbox._get_customer,
    "list_orders": Toolbox._list_orders,
    "get_order": Toolbox._get_order,
    "browse": Toolbox._browse,
    "calculator": Toolbox._calculator,
    "cancel_order": Toolbox._cancel_order,
    "request_return": Toolbox._request_return,
}
