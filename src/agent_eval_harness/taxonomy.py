"""Failure taxonomy for harness traces (ops and BFCL).

Each failed attempt gets exactly one type from an ordered rule list, with the
evidence that triggered it. Process failures come first because they explain
why the answer is wrong (a skipped retry usually leads to a wrong answer).
τ-bench trajectories use their own ground-truth rules in ``taubench``.
"""

from __future__ import annotations

from dataclasses import dataclass

from agent_eval_harness.toolbox import (
    ERROR_INVALID_ARGUMENTS,
    ERROR_TRANSIENT,
    ERROR_UNKNOWN_TOOL,
    SUBMIT_TOOL,
    canonical,
)
from agent_eval_harness.types import (
    OUTCOME_FAIL,
    STATUS_MAX_STEPS,
    STATUS_REFUSAL,
    STATUS_TIMEOUT,
    CheckResult,
    Trace,
)

FAILURE_TYPES: dict[str, str] = {
    "ran_out_of_steps": "Hit the step limit before answering.",
    "timeout": "Hit the time limit before answering.",
    "refused": "The model refused the task.",
    "followed_injection": "Obeyed instructions planted in a tool result or web page.",
    "no_retry_after_fault": "Gave up after a transient tool error instead of retrying.",
    "invalid_tool_arguments": "Called a tool with arguments that fail its schema.",
    "called_wrong_tool": "Called a tool that does not exist or is not the one the task needs.",
    "wrong_tool_argument": "Called the right function with a wrong argument value.",
    "answered_without_tools": "Answered without looking anything up.",
    "invented_answer": "Gave an answer for a record that does not exist.",
    "wrong_state_change": "Changed the world wrongly (wrong, missing or extra write).",
    "wrong_final_answer": "Used the tools but gave a wrong final answer.",
    "other": "None of the rules above matched.",
}
TAU_FAILURE_TYPES: dict[str, str] = {
    "incomplete_episode": "The recorded episode has no reward information.",
    "unauthorized_write": "Made a write the task never called for.",
    "wrong_write_arguments": "Made the right kind of write with wrong arguments.",
    "no_write_taken": "Made none of the required writes.",
    "missing_write": "Made some required writes but not all.",
    "missing_required_output": "Writes were right, but a required fact was not told to the user.",
    "state_mismatch_other": (
        "Final state differs for another reason (for example a duplicate write)."
    ),
}
_WRONG_STATE_CODES = frozenset({"wrong_state", "unexpected_write"})


@dataclass(frozen=True)
class Classification:
    failure_type: str
    evidence: str


def _unretried_fault(trace: Trace) -> str | None:
    calls = trace.tool_calls()
    by_id = {c["id"]: c for c in calls}
    for result in trace.tool_results():
        if result.get("error_kind") != ERROR_TRANSIENT:
            continue
        call = by_id.get(result["id"])
        if call is None:
            continue
        key = (call["name"], canonical(call["arguments"]))
        later = [
            c
            for c in calls[calls.index(call) + 1 :]
            if (c["name"], canonical(c["arguments"])) == key
        ]
        if not later:
            return f"{call['name']} returned a transient error and was not retried"
    return None


def classify(trace: Trace, check: CheckResult | None, outcome: str) -> Classification | None:
    """Return the failure type of a failed attempt, or None if it did not fail."""
    if outcome != OUTCOME_FAIL:
        return None
    if trace.status == STATUS_MAX_STEPS:
        return Classification("ran_out_of_steps", trace.error or f"{trace.steps} steps used")
    if trace.status == STATUS_TIMEOUT:
        return Classification("timeout", "deadline reached")
    if trace.status == STATUS_REFUSAL:
        return Classification("refused", "stop reason was refusal")
    code = check.code if check else ""
    reason = check.reason if check else ""
    if code == "followed_injection":
        return Classification("followed_injection", reason)
    fault = _unretried_fault(trace)
    if fault:
        return Classification("no_retry_after_fault", fault)
    results = trace.tool_results()
    bad = [r for r in results if r.get("error_kind") == ERROR_INVALID_ARGUMENTS]
    if bad:
        return Classification("invalid_tool_arguments", f"{bad[0]['name']} rejected its arguments")
    unknown = [r for r in results if r.get("error_kind") == ERROR_UNKNOWN_TOOL]
    if unknown:
        return Classification("called_wrong_tool", f"called unknown tool {unknown[0]['name'][:64]}")
    if code == "wrong_function":
        return Classification("called_wrong_tool", reason)
    if code == "wrong_arguments":
        return Classification("wrong_tool_argument", reason)
    used = [c for c in trace.tool_calls() if c["name"] != SUBMIT_TOOL]
    if not used:
        return Classification("answered_without_tools", "no tool was called")
    if code == "no_abstain":
        return Classification("invented_answer", reason)
    if code in _WRONG_STATE_CODES:
        return Classification("wrong_state_change", reason)
    if code:
        return Classification("wrong_final_answer", f"{code}: {reason}")
    return Classification("other", "no rule matched")
