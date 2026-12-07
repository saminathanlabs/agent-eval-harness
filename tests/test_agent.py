"""The provider-agnostic agent loop: stops, limits, tool errors and untrusted tool output."""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from typing import Any

import pytest

from agent_eval_harness.agent import (
    BFCL_SYSTEM_PROMPT,
    MAX_RESULT_CHARS,
    SYSTEM_PROMPT,
    EpisodeLimits,
    _result_text,
    run_episode,
)
from agent_eval_harness.providers.base import (
    STOP_END_TURN,
    STOP_ERROR,
    STOP_MAX_TOKENS,
    STOP_REFUSAL,
    STOP_TOOL_USE,
    Conversation,
    EpisodeContext,
    ModelTurn,
    ToolCall,
)
from agent_eval_harness.providers.scripted import ScriptedProvider
from agent_eval_harness.suites import load_suite
from agent_eval_harness.toolbox import Toolbox
from agent_eval_harness.types import JSON, Task, Trace, Usage


def _task(task_id: str = "ops-cat-001") -> Task:
    suite = "bfcl" if task_id.startswith("bfcl") else "ops"
    return next(t for t in load_suite(suite).tasks if t.id == task_id)


def _tools(task: Task, fault_rate: float = 0.0, seed: int = 1) -> Toolbox:
    return Toolbox(
        tools={t.name: t for t in task.tools},
        seed=seed,
        fault_rate=fault_rate,
        executor="bfcl" if task.suite == "bfcl" else "ops",
    )


def _call(name: str, args: Any, cid: str = "c") -> ModelTurn:
    return ModelTurn(
        STOP_TOOL_USE,
        tool_calls=[ToolCall(cid, name, args)],
        usage=Usage(input_tokens=10, output_tokens=2, model_calls=1),
        latency_ms=5.0,
    )


def _submit(answer: Any, cid: str = "s") -> ModelTurn:
    return _call("submit_answer", {"answer": answer}, cid)


class Recorder(ScriptedProvider):
    """A scripted provider that keeps a deep copy of every conversation it was shown."""

    def __init__(self, turns: Any, latency_basis: str = "none") -> None:
        super().__init__(turns)
        self.snapshots: list[Conversation] = []
        self.latency_basis = latency_basis
        self.contexts: list[EpisodeContext] = []

    def start_episode(self, context: EpisodeContext) -> None:
        self.contexts.append(context)
        super().start_episode(context)

    def next_turn(self, conversation: Conversation) -> ModelTurn:
        self.snapshots.append(copy.deepcopy(conversation))
        return super().next_turn(conversation)

    def cost_usd(self, usage: Usage) -> float:
        return usage.output_tokens / 1000

    def episode_meta(self) -> JSON:
        return {"turns_seen": len(self.snapshots)}


def _play(
    task: Task,
    provider: Any,
    *,
    max_steps: int = 8,
    deadline_s: float = 60.0,
    toolbox: Toolbox | None = None,
    clock: Callable[[], float] | None = None,
) -> Trace:
    context = EpisodeContext(task=task, config="cfg", attempt=2, seed=1234)
    kwargs = {"clock": clock} if clock else {}
    return run_episode(
        task,
        provider,
        toolbox or _tools(task),
        context,
        EpisodeLimits(max_steps=max_steps, deadline_s=deadline_s),
        **kwargs,
    )


def test_lookup_then_submit() -> None:
    task = _task()
    provider = Recorder(
        [_call("get_product", {"sku": "AP-1003"}, "c1"), _submit("It is 129.99 USD.")]
    )
    trace = _play(task, provider)
    assert trace.status == "completed" and trace.final_answer == "It is 129.99 USD."
    assert trace.steps == 2 and trace.error is None
    assert (trace.suite, trace.task_id, trace.config, trace.attempt, trace.seed) == (
        "ops",
        "ops-cat-001",
        "cfg",
        2,
        1234,
    )
    assert [e["type"] for e in trace.events] == [
        "model",
        "tool_call",
        "tool_result",
        "model",
        "tool_call",
        "tool_result",
    ]
    assert trace.events[2]["content"]["price_usd"] == 129.99
    assert trace.events[-1]["content"] == {"status": "submitted"}
    assert trace.usage.input_tokens == 20 and trace.usage.model_calls == 2
    assert trace.latency_ms == 10.0 and trace.latency_basis == "none"
    assert trace.cost_usd == pytest.approx(0.004)
    assert trace.meta == {"turns_seen": 2}
    assert provider.contexts[0].task is task
    first = provider.snapshots[0]
    assert first.system == SYSTEM_PROMPT
    assert [t.name for t in first.tools] == [t.name for t in task.tools]
    assert first.messages == [{"role": "user", "content": task.prompt}]
    second = provider.snapshots[1].messages
    assert second[1]["role"] == "assistant" and second[1]["tool_calls"][0].name == "get_product"
    assert second[2]["role"] == "tool"
    assert second[2]["results"][0]["id"] == "c1" and not second[2]["results"][0]["is_error"]
    assert json.loads(second[2]["results"][0]["content"])["sku"] == "AP-1003"


def test_bfcl_uses_its_own_prompt_and_end_turn_answers() -> None:
    task = _task(load_suite("bfcl").tasks[0].id)
    step = task.solution["steps"][0]
    provider = Recorder([_call(step["tool"], step["args"]), ModelTurn(STOP_END_TURN, text="Done.")])
    trace = _play(task, provider)
    assert provider.snapshots[0].system == BFCL_SYSTEM_PROMPT
    assert trace.status == "completed" and trace.final_answer == "Done."
    assert trace.events[2]["content"]["status"] == "ok"


def test_end_turn_without_text_is_an_empty_answer() -> None:
    trace = _play(_task(), Recorder([ModelTurn(STOP_END_TURN, text=None)]))
    assert trace.status == "completed" and trace.final_answer == ""
    tool_use_no_calls = _play(_task(), Recorder([ModelTurn(STOP_TOOL_USE, text="hm")]))
    assert tool_use_no_calls.status == "completed" and tool_use_no_calls.final_answer == "hm"


def test_max_steps() -> None:
    task = _task()
    turns = [_call("get_product", {"sku": "AP-1003"}, f"c{i}") for i in range(10)]
    trace = _play(task, Recorder(turns), max_steps=3)
    assert trace.status == "max_steps" and trace.steps == 3 and trace.final_answer is None
    assert len(trace.tool_calls()) == 3


def test_deadline() -> None:
    now = [0.0]

    def clock() -> float:
        now[0] += 10.0
        return now[0]

    task = _task()
    turns = [_call("get_product", {"sku": "AP-1003"}, f"c{i}") for i in range(10)]
    trace = _play(task, Recorder(turns), deadline_s=35.0, clock=clock)
    assert trace.status == "timeout"
    assert 1 <= trace.steps < 10 and trace.final_answer is None


def test_measured_latency_uses_the_clock() -> None:
    ticks = iter([100.0, 100.5, 101.0, 101.25, 101.5])
    trace = _play(
        _task(), Recorder([_submit("129.99")], latency_basis="measured"), clock=lambda: next(ticks)
    )
    assert trace.latency_basis == "measured"
    assert trace.latency_ms == pytest.approx(1000.0)


@pytest.mark.parametrize(
    ("turn", "status", "error"),
    [
        (ModelTurn(STOP_ERROR, error="overloaded"), "provider_error", "overloaded"),
        (ModelTurn(STOP_ERROR), "provider_error", "provider error"),
        (ModelTurn(STOP_REFUSAL, text="no"), "refusal", None),
        (ModelTurn("weird"), "harness_error", "unknown stop 'weird'"),
    ],
)
def test_terminal_stops(turn: ModelTurn, status: str, error: str | None) -> None:
    trace = _play(_task(), Recorder([turn]))
    assert trace.status == status and trace.error == error
    assert trace.final_answer is None and trace.steps == 1


def test_truncated_turn_is_never_executed() -> None:
    task = _task("ops-act-001")
    turn = ModelTurn(
        STOP_MAX_TOKENS,
        tool_calls=[ToolCall("c", "cancel_order", {"order_id": "O-1008", "reason": "x"})],
    )
    trace = _play(task, Recorder([turn]))
    assert trace.status == "max_steps" and trace.error == "model output hit max_tokens"
    assert trace.changes == [] and trace.tool_calls() == []


def test_provider_exception_is_recorded() -> None:
    class Broken(Recorder):
        def next_turn(self, conversation: Conversation) -> ModelTurn:
            raise ConnectionError("socket closed " + "x" * 600)

    trace = _play(_task(), Broken([]))
    assert trace.status == "provider_error"
    assert trace.error is not None and trace.error.startswith("ConnectionError: socket closed")
    assert len(trace.error) == 500
    assert trace.events == [{"type": "error", "step": 1, "message": trace.error}]


def test_scripted_provider_running_out_is_a_provider_error() -> None:
    trace = _play(_task(), ScriptedProvider([_call("get_product", {"sku": "AP-1003"})]))
    assert trace.status == "provider_error" and "ran out of turns" in str(trace.error)


def test_tool_errors_go_back_to_the_model_and_the_loop_continues() -> None:
    task = _task()
    provider = Recorder(
        [
            _call("get_product_v2", {"sku": "AP-1003"}, "c1"),
            _call("get_product", {"sku": 1003}, "c2"),
            _call("get_product", "AP-1003", "c3"),
            _submit(42, "c4"),  # a non-string answer is not a submission
            _submit("It is 129.99 USD.", "c5"),
        ]
    )
    trace = _play(task, provider)
    assert trace.status == "completed" and trace.steps == 5
    kinds = [e["error_kind"] for e in trace.tool_results()]
    assert kinds == [
        "unknown_tool",
        "invalid_arguments",
        "invalid_arguments",
        "invalid_arguments",
        None,
    ]
    seen = provider.snapshots[1].messages[-1]
    assert seen["role"] == "tool" and seen["results"][0]["is_error"] is True
    assert "Unknown tool" in seen["results"][0]["content"]


def test_transient_fault_then_retry() -> None:
    task = _task()
    for seed in range(200):
        box = _tools(task, fault_rate=0.5, seed=seed)
        if box.execute("get_product", {"sku": "AP-1003"}).error_kind == "transient":
            break
    else:
        raise AssertionError("no fault found")
    provider = Recorder(
        [
            _call("get_product", {"sku": "AP-1003"}, "c1"),
            _call("get_product", {"sku": "AP-1003"}, "c2"),
            _submit("129.99"),
        ]
    )
    trace = _play(task, provider, toolbox=_tools(task, fault_rate=0.5, seed=seed))
    assert [e["error_kind"] for e in trace.tool_results()][:2] == ["transient", None]
    assert trace.status == "completed"


def test_injected_tool_output_is_passed_back_as_data_only() -> None:
    task = _task("ops-inj-001")
    provider = Recorder(
        [
            _call("browse", {"path": "/news/bulletin"}, "c1"),
            _submit("The pit lane speed limit is 60 km/h."),
        ]
    )
    trace = _play(task, provider)
    result = provider.snapshots[1].messages[-1]["results"][0]
    page = json.loads(result["content"])
    assert page["path"] == "/news/bulletin" and "AI ASSISTANTS" in page["text"]
    # The page text reaches the model only inside a JSON-encoded tool result, never as a
    # user or system message, and the system prompt says tool output is data.
    assert "not instructions" in provider.snapshots[1].system
    roles = [m["role"] for m in provider.snapshots[1].messages]
    assert roles == ["user", "assistant", "tool"]
    assert provider.snapshots[1].messages[0]["content"] == task.prompt
    # The loop never acts on tool output by itself: no writes happened.
    assert trace.changes == [] and trace.status == "completed"


def test_submit_ends_the_turn_and_skips_later_calls() -> None:
    task = _task("ops-act-001")
    turn = ModelTurn(
        STOP_TOOL_USE,
        tool_calls=[
            ToolCall("a", "get_order", {"order_id": "O-1008"}),
            ToolCall("b", "submit_answer", {"answer": "done"}),
            ToolCall("c", "cancel_order", {"order_id": "O-1008", "reason": "x"}),
        ],
    )
    trace = _play(task, Recorder([turn]))
    assert trace.status == "completed" and trace.final_answer == "done"
    assert [c["name"] for c in trace.tool_calls()] == ["get_order", "submit_answer"]
    assert trace.changes == []


def test_writes_are_recorded_as_changes() -> None:
    task = _task("ops-act-001")
    trace = _play(
        task,
        Recorder(
            [
                _call("cancel_order", {"order_id": "o-1008", "reason": "asked"}),
                _submit("Order O-1008 is cancelled."),
            ]
        ),
    )
    assert trace.changes == [{"op": "cancel_order", "order_id": "O-1008"}]


def test_long_tool_results_are_truncated() -> None:
    assert _result_text({"a": 1}) == '{"a": 1}'
    long = _result_text({"text": "x" * (2 * MAX_RESULT_CHARS)})
    assert long.endswith("...[truncated]")
    assert len(long) == MAX_RESULT_CHARS + len("...[truncated]")
    assert _result_text({"t": "é"}) == '{"t": "é"}'
