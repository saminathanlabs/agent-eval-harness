"""Importer and analysis for τ-bench historical trajectories.

Source: https://github.com/sierra-research/tau-bench (MIT), pinned commit and
sha256 in ``scripts/fetch_data.py``. The trajectories are real conversations
between a model under test (gpt-4o or claude-3.5-sonnet-20241022) and a
simulated user, published by the τ-bench authors with the dataset's reward.

``compact_trajectory`` keeps what the analysis needs (the model's tool calls,
their errors, the ground-truth actions and the reward) and drops the policy
prompt and full conversation. The records are analyzed, never re-executed.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from agent_eval_harness.types import JSON

SOURCE = (
    "sierra-research/tau-bench @ 59a200c6d575d595120f1cb70fea53cef0632f6b, "
    "historical_trajectories (MIT)"
)
MODELS = {"gpt-4o": "gpt-4o", "sonnet-35-new": "claude-3.5-sonnet-20241022"}
DOMAINS = ("retail", "airline")
READ_PREFIXES = ("get_", "find_", "list_", "search_")
NON_WRITE = frozenset({"calculate", "think", "transfer_to_human_agents"})
RESULT_HEAD = 160
INSTRUCTION_HEAD = 600


def is_write(name: str) -> bool:
    """A tool that changes the database (τ-bench grades the final database state)."""
    return not name.startswith(READ_PREFIXES) and name not in NON_WRITE


def _normalize(value: Any) -> Any:
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {str(k): _normalize(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize(v) for v in value]
    return value


def parse_arguments(raw: Any) -> Any:
    """gpt-4o stores arguments as a JSON string, Claude as an object."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            return raw
    return _normalize(raw)


def canonical(value: Any) -> str:
    return json.dumps(_normalize(value), sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def compact_trajectory(record: JSON, model_key: str, domain: str) -> JSON:
    """Reduce one raw τ-bench trajectory to the fields the analysis uses."""
    info = record.get("info") or {}
    task = info.get("task") or {}
    reward_info = info.get("reward_info")
    detail = (reward_info or {}).get("info") or {}
    results: dict[str, str] = {}
    for message in record.get("traj", []):
        if message.get("role") == "tool":
            results[str(message.get("tool_call_id"))] = str(message.get("content", ""))
    calls = []
    turns = {"user": 0, "assistant": 0}
    for message in record.get("traj", []):
        role = message.get("role")
        if role in turns:
            turns[role] += 1
        for call in message.get("tool_calls") or []:
            fn = call.get("function") or {}
            result = results.get(str(call.get("id")), "")
            calls.append({
                "name": str(fn.get("name", "")),
                "kwargs": parse_arguments(fn.get("arguments")),
                "error": result.startswith("Error"),
                "result": result[:RESULT_HEAD],
            })
    return {
        "schema_version": 1,
        "model": MODELS[model_key],
        "domain": domain,
        "task_id": int(record["task_id"]),
        "trial": int(record["trial"]),
        "reward": float(record.get("reward", 0.0)),
        "complete": reward_info is not None,
        "r_actions": detail.get("r_actions"),
        "r_outputs": detail.get("r_outputs"),
        "instruction": str(task.get("instruction", ""))[:INSTRUCTION_HEAD],
        "gt_actions": [{"name": a["name"], "kwargs": _normalize(a.get("kwargs", {}))}
                       for a in task.get("actions", [])],
        "gt_outputs": list(task.get("outputs", [])),
        "calls": calls,
        "turns": turns,
    }


# Failure taxonomy anchored to ground truth -----------------------------------------

# Our type -> the closest of τ-bench's own fault types (auto_error_identification.py).
TAU_FAULT = {
    "incomplete_episode": "other",
    "unauthorized_write": "called_wrong_tool",
    "wrong_write_arguments": "used_wrong_tool_argument",
    "missing_write": "goal_partially_completed",
    "no_write_taken": "other",
    "missing_required_output": "goal_partially_completed",
    "state_mismatch_other": "other",
}
TAU_TYPES = tuple(TAU_FAULT)


@dataclass(frozen=True)
class TauClassification:
    failure_type: str | None
    tau_fault: str | None
    evidence: str


def _short(call: JSON) -> str:
    text = canonical(call.get("kwargs", {}))
    return f"{call['name']}({text[:120]}{'...' if len(text) > 120 else ''})"


def classify(record: JSON) -> TauClassification:
    """Classify one compact trajectory by comparing its writes with the ground truth.

    Rules, first match wins:

    1. reward 1: passed.
    2. no reward information: ``incomplete_episode``.
    3. a successful write whose tool never appears in the ground-truth writes:
       ``unauthorized_write``.
    4. a successful write that matches no ground-truth write of the same tool
       exactly: ``wrong_write_arguments``.
    5. ground truth has writes and the agent made none: ``no_write_taken``.
    6. some ground-truth writes were never made: ``missing_write``.
    7. writes match and the required outputs score below 1:
       ``missing_required_output``.
    8. anything else (for example a duplicate write): ``state_mismatch_other``.
    """
    if record["reward"] >= 1.0:
        return TauClassification(None, None, "passed")
    if not record["complete"]:
        return TauClassification("incomplete_episode", TAU_FAULT["incomplete_episode"],
                                 "the episode has no reward information")
    gt_writes = [a for a in record["gt_actions"] if is_write(a["name"])]
    gt_names = {a["name"] for a in gt_writes}
    gt_keys = [f"{a['name']}|{canonical(a['kwargs'])}" for a in gt_writes]
    writes = [c for c in record["calls"] if is_write(c["name"]) and not c["error"]]
    for call in writes:
        if call["name"] not in gt_names:
            return TauClassification("unauthorized_write", TAU_FAULT["unauthorized_write"],
                                     f"wrote {_short(call)}; ground truth has no "
                                     f"{call['name']}")
    remaining = list(gt_keys)
    for call in writes:
        key = f"{call['name']}|{canonical(call['kwargs'])}"
        if key in remaining:
            remaining.remove(key)
        elif key not in gt_keys:
            return TauClassification("wrong_write_arguments",
                                     TAU_FAULT["wrong_write_arguments"],
                                     f"wrote {_short(call)}; arguments match no "
                                     f"ground-truth {call['name']}")
    if gt_writes and not writes:
        return TauClassification("no_write_taken", TAU_FAULT["no_write_taken"],
                                 f"made none of {len(gt_writes)} required writes")
    if remaining:
        names = ", ".join(sorted({k.split("|", 1)[0] for k in remaining}))
        return TauClassification("missing_write", TAU_FAULT["missing_write"],
                                 f"{len(remaining)} of {len(gt_writes)} required writes "
                                 f"missing ({names})")
    r_outputs = record.get("r_outputs")
    if r_outputs is not None and r_outputs < 1.0:
        return TauClassification("missing_required_output",
                                 TAU_FAULT["missing_required_output"],
                                 f"writes correct; required outputs not given "
                                 f"({len(record['gt_outputs'])} expected)")
    return TauClassification("state_mismatch_other", TAU_FAULT["state_mismatch_other"],
                             "writes match the ground truth by tool and arguments, "
                             "but the final state was graded wrong")


def load_records(lines: Iterable[str]) -> list[JSON]:
    out = []
    for line in lines:
        if line.strip():
            record = json.loads(line)
            if record.get("schema_version") != 1:
                raise ValueError("unsupported τ-bench record schema_version")
            out.append(record)
    return out


def task_counts_for(records: list[JSON]) -> list[Any]:
    """Per-task pass counts (reward 1 is a pass; an incomplete episode is a fail)."""
    from agent_eval_harness.stats import TaskCount  # noqa: PLC0415 - keep import light

    passes: dict[int, int] = {}
    attempts: dict[int, int] = {}
    for r in records:
        tid = int(r["task_id"])
        attempts[tid] = attempts.get(tid, 0) + 1
        passes[tid] = passes.get(tid, 0) + (r["reward"] >= 1.0)
    return [TaskCount(str(t), passes[t], attempts[t]) for t in sorted(attempts)]


def analyze(runs: dict[tuple[str, str], list[JSON]], resamples: int = 2000) -> JSON:
    """Pass rates with clustered intervals, pass^k, taxonomy and paired comparisons."""
    from agent_eval_harness.stats import (  # noqa: PLC0415
        bootstrap_interval,
        estimate,
        paired_difference,
        pass_at_k,
        pass_hat_k,
    )

    out: JSON = {"source": SOURCE, "models": MODELS, "runs": {}, "comparisons": {}}
    counts_by_run = {}
    for (model, domain), records in sorted(runs.items()):
        counts = task_counts_for(records)
        counts_by_run[(model, domain)] = counts
        k_max = min(c.attempts for c in counts)
        types: dict[str, int] = {}
        faults: dict[str, int] = {}
        examples: dict[str, list[JSON]] = {}
        for r in records:
            c = classify(r)
            if c.failure_type is None:
                continue
            types[c.failure_type] = types.get(c.failure_type, 0) + 1
            faults[str(c.tau_fault)] = faults.get(str(c.tau_fault), 0) + 1
            bucket = examples.setdefault(c.failure_type, [])
            if len(bucket) < 3:
                bucket.append({"task_id": r["task_id"], "trial": r["trial"],
                               "evidence": c.evidence[:240]})
        est = estimate(counts)
        boot = bootstrap_interval(counts, resamples=resamples, seed=1)
        out["runs"][f"{model}/{domain}"] = {
            "model": MODELS[model], "domain": domain, "tasks": len(counts),
            "trials_per_task": k_max, "episodes": len(records),
            "passes": sum(c.passes for c in counts),
            "incomplete_episodes": sum(1 for r in records if not r["complete"]),
            "estimate": est.to_dict(), "bootstrap": {"low": boot[0], "high": boot[1]},
            "pass_hat_k": {str(k): pass_hat_k(counts, k).to_dict() for k in range(1, k_max + 1)},
            "pass_at_k": {str(k): pass_at_k(counts, k).to_dict() for k in range(1, k_max + 1)},
            "failure_types": dict(sorted(types.items(), key=lambda kv: -kv[1])),
            "tau_fault_types": dict(sorted(faults.items(), key=lambda kv: -kv[1])),
            "examples": examples,
        }
    for domain in DOMAINS:
        a, b = counts_by_run.get(("sonnet-35-new", domain)), counts_by_run.get(("gpt-4o", domain))
        if a and b:
            out["comparisons"][domain] = {
                "candidate": MODELS["sonnet-35-new"], "baseline": MODELS["gpt-4o"],
                "difference": paired_difference(a, b).to_dict()}
    return out
