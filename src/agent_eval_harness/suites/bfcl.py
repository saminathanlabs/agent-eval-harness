"""Adapter for the Berkeley Function Calling Leaderboard (BFCL v4), ``simple_python``.

Source: https://github.com/ShishirPatil/gorilla (Apache-2.0), pinned commit in
``scripts/fetch_data.py``. Each item is one user request and one function; the
agent must call the function with arguments that match the dataset's list of
acceptable values. Arguments are graded structurally (see ``checkers``), never
with ``eval``.

Function names such as ``math.factorial`` are not valid tool names for every
provider, so ``.`` is mapped to ``-`` reversibly (BFCL names never contain ``-``).
"""

from __future__ import annotations

from typing import Any

from agent_eval_harness.schema import compile_schema
from agent_eval_harness.types import JSON, Task, ToolSpec

SOURCE = (
    "BFCL v4 simple_python, ShishirPatil/gorilla @ 6ea57973c7a6097fd7c5915698c54c17c5b1b6c8 "
    "(Apache-2.0)"
)
SUBSET_STEP = 10
SUBSET_SIZE = 40


def sanitize_name(name: str) -> str:
    if "-" in name:
        raise ValueError(
            f"BFCL name {name!r} already contains '-', so the mapping would not be reversible"
        )
    return name.replace(".", "-")


def restore_name(name: str) -> str:
    return name.replace("-", ".")


def subset_ids() -> list[str]:
    """The fixed, documented subset: every 10th item, 40 items in total."""
    return [f"simple_python_{i}" for i in range(0, SUBSET_STEP * SUBSET_SIZE, SUBSET_STEP)]


def select_subset(questions: list[JSON], answers: list[JSON]) -> list[JSON]:
    """Join BFCL question and answer records for the fixed subset."""
    by_q = {q["id"]: q for q in questions}
    by_a = {a["id"]: a for a in answers}
    out = []
    for item_id in subset_ids():
        q, a = by_q[item_id], by_a[item_id]
        out.append(
            {
                "id": item_id,
                "question": q["question"],
                "function": q["function"],
                "ground_truth": a["ground_truth"],
            }
        )
    return out


def gold_arguments(ground_truth: JSON, required: list[str]) -> JSON:
    """Pick one acceptable argument set from BFCL's list of acceptable values."""
    args: JSON = {}
    for param, values in ground_truth.items():
        if not isinstance(values, list) or not values:
            raise ValueError(f"param {param}: expected a non-empty list of acceptable values")
        if "" in values and param not in required:
            continue
        choice = next((v for v in values if v != ""), None)
        if choice is not None:
            args[param] = _gold_value(choice)
    return args


def _gold_value(value: Any) -> Any:
    if isinstance(value, dict):
        out = {}
        for key, options in value.items():
            if isinstance(options, list) and options:
                pick = next((v for v in options if v != ""), None)
                if pick is not None:
                    out[key] = _gold_value(pick)
            else:
                out[key] = options
        return out
    return value


def build_bfcl_tasks(subset: list[JSON]) -> list[Task]:
    """Turn the vendored subset into ``Task`` records."""
    tasks = []
    for item in subset:
        if len(item["function"]) != 1 or len(item["ground_truth"]) != 1:
            raise ValueError(f"{item['id']}: expected exactly one function and one answer")
        fn = item["function"][0]
        ((gt_name, gt_args),) = item["ground_truth"][0].items()
        if gt_name != fn["name"]:
            raise ValueError(f"{item['id']}: answer names a different function")
        compile_schema(fn["parameters"], dialect="bfcl")
        name = sanitize_name(fn["name"])
        params = _to_json_schema(fn["parameters"])
        required = list(fn["parameters"].get("required", []))
        turns = item["question"][0]
        prompt = "\n".join(t["content"] for t in turns if t["role"] == "user")
        tasks.append(
            Task(
                id=f"bfcl-{item['id']}",
                suite="bfcl",
                category="function_calling",
                prompt=prompt,
                tools=(ToolSpec(name, str(fn.get("description", "")), params),),
                check={
                    "type": "bfcl",
                    "function": name,
                    "original_name": fn["name"],
                    "ground_truth": gt_args,
                    "required": required,
                },
                solution={
                    "steps": [{"tool": name, "args": gold_arguments(gt_args, required)}],
                    "answer": "Done.",
                },
                max_steps=4,
                source=SOURCE,
            )
        )
    return tasks


_TYPE_MAP = {"dict": "object", "float": "number", "tuple": "array"}


def _to_json_schema(schema: JSON) -> JSON:
    """Rewrite BFCL type names into standard JSON Schema for providers and validation."""
    out: JSON = {}
    for key, value in schema.items():
        if key == "optional":
            continue
        if key == "type":
            if value == "any":
                continue
            out["type"] = _TYPE_MAP.get(value, value)
        elif key == "properties":
            out["properties"] = {k: _to_json_schema(v) for k, v in value.items()}
        elif key == "items":
            out["items"] = _to_json_schema(value)
        else:
            out[key] = value
    return out
