"""Live Claude adapter, tested only against an SDK-shaped fake client (no network, no spend)."""

from __future__ import annotations

import sys
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from agent_eval_harness.agent import EpisodeLimits, run_episode
from agent_eval_harness.pricing import PricingError, call_cost
from agent_eval_harness.providers import anthropic as provider_mod
from agent_eval_harness.providers.anthropic import (
    MAX_PAUSE_CONTINUES,
    AnthropicProvider,
    _usage,
    tool_param,
)
from agent_eval_harness.providers.base import (
    STOP_END_TURN,
    STOP_ERROR,
    STOP_MAX_TOKENS,
    STOP_REFUSAL,
    STOP_TOOL_USE,
    Conversation,
    EpisodeContext,
    ToolCall,
)
from agent_eval_harness.suites import load_suite
from agent_eval_harness.toolbox import Toolbox
from agent_eval_harness.types import Task, ToolSpec, Usage

MODEL = "claude-opus-5-5"


# SDK-shaped fakes --------------------------------------------------------------------------


def text(value: str) -> Any:
    return SimpleNamespace(type="text", text=value)


def thinking(value: str = "let me think") -> Any:
    return SimpleNamespace(type="thinking", thinking=value, signature="sig")


def tool_use(cid: str, name: str, args: Any) -> Any:
    return SimpleNamespace(type="tool_use", id=cid, name=name, input=args)


def server_tool(cid: str = "srv_1") -> Any:
    return SimpleNamespace(type="server_tool_use", id=cid, name="web_search", input={"q": "x"})


def usage(i: int = 100, o: int = 20, cr: int = 0, cw: int = 0) -> Any:
    return SimpleNamespace(
        input_tokens=i, output_tokens=o, cache_read_input_tokens=cr, cache_creation_input_tokens=cw
    )


def response(content: list[Any], stop: str, use: Any = None) -> Any:
    return SimpleNamespace(content=content, stop_reason=stop, usage=use or usage())


class FakeMessages:
    def __init__(self, replies: list[Any]) -> None:
        self.replies = list(replies)
        self.requests: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        # Snapshot the request (messages are rebuilt each call, so a shallow copy is enough).
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        reply = self.replies.pop(0)
        if isinstance(reply, BaseException):
            raise reply
        return reply


class FakeClient:
    def __init__(self, replies: list[Any]) -> None:
        self.messages = FakeMessages(replies)


def _task(task_id: str = "ops-cat-001") -> Task:
    return next(t for t in load_suite("ops").tasks if t.id == task_id)


def _provider(
    replies: list[Any], model: str = MODEL, effort: str = "medium", max_tokens: int = 2048
) -> tuple[AnthropicProvider, FakeClient]:
    client = FakeClient(replies)
    provider = AnthropicProvider(model, effort, max_tokens, client=client)
    provider.start_episode(EpisodeContext(_task(), "live", 1, 1))
    return provider, client


def _conversation(task: Task | None = None) -> Conversation:
    task = task or _task()
    return Conversation(
        system="SYS", tools=list(task.tools), messages=[{"role": "user", "content": task.prompt}]
    )


# Requests ----------------------------------------------------------------------------------


def test_request_kwargs() -> None:
    provider, client = _provider(
        [response([text("hi")], "end_turn")], effort="high", max_tokens=3000
    )
    task = _task()
    provider.next_turn(_conversation(task))
    (request,) = client.messages.requests
    assert set(request) == {
        "model",
        "max_tokens",
        "system",
        "tools",
        "messages",
        "thinking",
        "output_config",
    }
    assert request["model"] == MODEL and request["max_tokens"] == 3000
    assert request["system"] == "SYS"
    assert request["thinking"] == {"type": "adaptive"}
    assert request["output_config"] == {"effort": "high"}
    assert request["messages"] == [{"role": "user", "content": task.prompt}]
    assert [t["name"] for t in request["tools"]] == [t.name for t in task.tools]
    for param, spec in zip(request["tools"], task.tools, strict=True):
        assert param == {
            "name": spec.name,
            "description": spec.description,
            "input_schema": spec.parameters,
        }
    # No sampling knobs, prefill or forced tool choice.
    assert "temperature" not in request and "tool_choice" not in request


def test_tool_param() -> None:
    spec = ToolSpec("f", "does f", {"type": "object", "properties": {}})
    assert tool_param(spec) == {
        "name": "f",
        "description": "does f",
        "input_schema": {"type": "object", "properties": {}},
    }


def test_unknown_model_fails_before_any_client_is_built() -> None:
    with pytest.raises(PricingError):
        AnthropicProvider("claude-unknown", "low", client=FakeClient([]))


def test_default_client_comes_from_the_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    # The SDK is an optional extra (CI does not install it), so stand in a module for it.
    anthropic = ModuleType("anthropic")
    monkeypatch.setitem(sys.modules, "anthropic", anthropic)

    built: list[Any] = []

    class StubSDK:
        def __init__(self) -> None:
            built.append(self)
            self.messages = FakeMessages([response([text("ok")], "end_turn")])

    anthropic.Anthropic = StubSDK  # type: ignore[attr-defined]
    provider = AnthropicProvider(MODEL, "low")
    assert len(built) == 1
    provider.start_episode(EpisodeContext(_task(), "live", 1, 1))
    assert provider.next_turn(_conversation()).text == "ok"


def test_provider_flags() -> None:
    provider, _ = _provider([])
    assert provider.agent_kind == "live" and provider.paid is True
    assert provider.cost_basis == "billed" and provider.latency_basis == "measured"
    assert provider.name == MODEL


# Turns -------------------------------------------------------------------------------------


def test_tool_use_turn() -> None:
    blocks = [
        thinking(),
        text("Looking it up. "),
        tool_use("tu_1", "get_product", {"sku": "AP-1003"}),
        text("One moment."),
    ]
    provider, _ = _provider([response(blocks, "tool_use", usage(i=500, o=60, cr=50, cw=10))])
    turn = provider.next_turn(_conversation())
    assert turn.stop == STOP_TOOL_USE
    assert turn.text == "Looking it up. One moment."
    assert turn.tool_calls == [ToolCall("tu_1", "get_product", {"sku": "AP-1003"})]
    assert turn.usage == Usage(500, 60, 50, 10, 1)
    assert turn.latency_ms >= 0.0 and turn.error is None


def test_end_turn_and_stop_sequence() -> None:
    provider, _ = _provider(
        [
            response([thinking(), text("All "), text("done.")], "end_turn"),
            response([text("stopped")], "stop_sequence"),
            response([], "end_turn"),
        ]
    )
    first = provider.next_turn(_conversation())
    assert first.stop == STOP_END_TURN and first.text == "All done." and first.tool_calls == []
    second = provider.next_turn(_conversation())
    assert second.stop == STOP_END_TURN and second.text == "stopped"
    empty = provider.next_turn(_conversation())
    assert empty.stop == STOP_END_TURN and empty.text is None


@pytest.mark.parametrize(
    ("stop", "expected"), [("max_tokens", STOP_MAX_TOKENS), ("refusal", STOP_REFUSAL)]
)
def test_max_tokens_and_refusal_end_the_attempt(stop: str, expected: str) -> None:
    provider, _ = _provider(
        [response([text("partial"), tool_use("t", "get_product", {"sku": "AP"})], stop)]
    )
    turn = provider.next_turn(_conversation())
    assert turn.stop == expected and turn.text == "partial"
    assert turn.tool_calls == [] and turn.usage.model_calls == 1
    assert provider.episode_meta()["stop_reasons"] == [stop]
    # The truncated turn is not kept for replay.
    with pytest.raises(RuntimeError, match="no recorded API content"):
        provider.to_messages(
            Conversation("s", [], [{"role": "assistant", "text": None, "tool_calls": []}])
        )


@pytest.mark.parametrize("stop", ["tool_use", "model_context_window_exceeded", "", "None"])
def test_unexpected_stop_reasons_are_errors(stop: str) -> None:
    provider, _ = _provider([response([text("x")], stop)])
    turn = provider.next_turn(_conversation())
    assert turn.stop == STOP_ERROR and turn.error == f"unexpected stop_reason {stop!r}"


def test_pause_turn_is_continued() -> None:
    paused = [server_tool(), text("Searching. ")]
    final = [text("Found it."), tool_use("tu_9", "get_product", {"sku": "AP-1003"})]
    provider, client = _provider(
        [
            response(paused, "pause_turn", usage(i=100, o=10)),
            response(final, "tool_use", usage(i=200, o=20)),
        ]
    )
    conv = _conversation()
    turn = provider.next_turn(conv)
    assert turn.stop == STOP_TOOL_USE and turn.text == "Searching. Found it."
    assert turn.tool_calls == [ToolCall("tu_9", "get_product", {"sku": "AP-1003"})]
    assert turn.usage.input_tokens == 300 and turn.usage.model_calls == 2
    first, second = client.messages.requests
    assert len(first["messages"]) == 1
    assert second["messages"][:1] == first["messages"]
    assert second["messages"][1] == {"role": "assistant", "content": paused}
    assert provider.episode_meta()["stop_reasons"] == ["pause_turn", "tool_use"]
    assert provider.episode_meta()["api_calls"] == 2
    # The whole turn (paused part included) is what gets replayed next time.
    conv.messages.append({"role": "assistant", "text": turn.text, "tool_calls": turn.tool_calls})
    assert provider.to_messages(conv)[1] == {"role": "assistant", "content": [*paused, *final]}


def test_pause_turn_gives_up_after_the_limit() -> None:
    replies = [response([text(f"p{i}")], "pause_turn") for i in range(MAX_PAUSE_CONTINUES + 1)]
    provider, client = _provider(replies)
    turn = provider.next_turn(_conversation())
    assert turn.stop == STOP_ERROR and turn.error == "pause_turn repeated without finishing"
    assert len(client.messages.requests) == MAX_PAUSE_CONTINUES + 1
    assert turn.usage.model_calls == MAX_PAUSE_CONTINUES + 1
    assert provider.episode_meta()["api_calls"] == MAX_PAUSE_CONTINUES + 1


def test_pause_then_end_turn_within_the_limit() -> None:
    replies = [response([text("a")], "pause_turn") for _ in range(MAX_PAUSE_CONTINUES)]
    replies.append(response([text("b")], "end_turn"))
    provider, client = _provider(replies)
    turn = provider.next_turn(_conversation())
    assert turn.stop == STOP_END_TURN and turn.text == "a" * MAX_PAUSE_CONTINUES + "b"
    last = client.messages.requests[-1]["messages"]
    assert [m["role"] for m in last] == ["user"] + ["assistant"] * MAX_PAUSE_CONTINUES


def test_an_exception_becomes_a_provider_error_in_the_loop() -> None:
    task = _task()

    class APIConnectionError(Exception):
        pass

    provider = AnthropicProvider(
        MODEL, "low", client=FakeClient([APIConnectionError("connection reset")])
    )
    with pytest.raises(APIConnectionError):
        provider.next_turn(_conversation())  # the adapter itself does not swallow errors
    client = FakeClient(
        [
            response(
                [tool_use("t1", "get_product", {"sku": "AP-1003"})],
                "tool_use",
                usage(i=1000, o=100),
            ),
            APIConnectionError("connection reset"),
        ]
    )
    provider = AnthropicProvider(MODEL, "low", client=client)
    trace = run_episode(
        task,
        provider,
        Toolbox(tools={t.name: t for t in task.tools}, seed=1),
        EpisodeContext(task, "live", 1, 1),
        EpisodeLimits(5, 60.0),
    )
    assert trace.status == "provider_error"
    assert trace.error == "APIConnectionError: connection reset"
    assert trace.events[-1] == {"type": "error", "step": 2, "message": trace.error}
    # The call that did succeed is still paid for.
    assert trace.cost_usd == pytest.approx((1000 * 4.0 + 100 * 20.0) / 1e6)
    assert trace.agent_kind == "live" and trace.cost_basis == "billed"
    assert trace.meta["api_calls"] == 1


# Conversation conversion -------------------------------------------------------------------


def test_to_messages_groups_tool_results_and_replays_assistant_content() -> None:
    blocks = [
        thinking("plan"),
        tool_use("a", "get_product", {"sku": "AP-1003"}),
        tool_use("b", "nope", {}),
    ]
    provider, _ = _provider([response(blocks, "tool_use")])
    conv = _conversation()
    turn = provider.next_turn(conv)
    conv.messages.append({"role": "assistant", "text": turn.text, "tool_calls": turn.tool_calls})
    conv.messages.append(
        {
            "role": "tool",
            "results": [
                {"id": "a", "name": "get_product", "content": '{"price": 1}', "is_error": False},
                {
                    "id": "b",
                    "name": "nope",
                    "content": '{"error": "Unknown tool"}',
                    "is_error": True,
                },
            ],
        }
    )
    out = provider.to_messages(conv)
    assert [m["role"] for m in out] == ["user", "assistant", "user"]
    assert out[1]["content"] == blocks  # verbatim, thinking block included
    assert out[1]["content"][0].type == "thinking"
    assert out[2]["content"] == [
        {"type": "tool_result", "tool_use_id": "a", "content": '{"price": 1}'},
        {
            "type": "tool_result",
            "tool_use_id": "b",
            "content": '{"error": "Unknown tool"}',
            "is_error": True,
        },
    ]


def test_to_messages_rejects_unknown_roles_and_unrecorded_turns() -> None:
    provider, _ = _provider([])
    with pytest.raises(RuntimeError, match="unknown message role"):
        provider.to_messages(Conversation("s", [], [{"role": "system", "content": "x"}]))
    with pytest.raises(RuntimeError, match="no recorded API content"):
        provider.to_messages(
            Conversation("s", [], [{"role": "assistant", "text": "x", "tool_calls": []}])
        )


def test_full_episode_through_the_agent_loop() -> None:
    task = _task()
    first = [thinking(), tool_use("tu_1", "get_product", {"sku": "AP-1003"})]
    second = [tool_use("tu_2", "submit_answer", {"answer": "It costs 129.99 USD."})]
    client = FakeClient(
        [
            response(first, "tool_use", usage(i=1000, o=50)),
            response(second, "tool_use", usage(i=1200, o=40, cr=800)),
        ]
    )
    provider = AnthropicProvider(MODEL, "medium", client=client)
    trace = run_episode(
        task,
        provider,
        Toolbox(tools={t.name: t for t in task.tools}, seed=1),
        EpisodeContext(task, "live", 1, 1),
        EpisodeLimits(5, 60.0),
    )
    assert trace.status == "completed" and trace.final_answer == "It costs 129.99 USD."
    replay = client.messages.requests[1]["messages"]
    assert [m["role"] for m in replay] == ["user", "assistant", "user"]
    assert replay[1]["content"] == first
    (result,) = replay[2]["content"]
    assert result["tool_use_id"] == "tu_1" and "129.99" in result["content"]
    assert "is_error" not in result
    assert trace.usage.input_tokens == 2200 and trace.usage.cache_read_tokens == 800
    expected = call_cost(MODEL, Usage(1000, 50, 0, 0, 1)) + call_cost(
        MODEL, Usage(1200, 40, 800, 0, 1)
    )
    assert trace.cost_usd == pytest.approx(expected)
    assert trace.meta == {
        "model": MODEL,
        "effort": "medium",
        "api_calls": 2,
        "stop_reasons": ["tool_use", "tool_use"],
    }


# Cost and metadata -------------------------------------------------------------------------


def test_cost_is_summed_per_call_so_tiers_are_per_request() -> None:
    haiku = "claude-haiku-5-5"
    provider, _ = _provider(
        [
            response([text("a")], "end_turn", usage(i=60_000, o=1_000)),
            response([text("b")], "end_turn", usage(i=60_000, o=1_000)),
        ],
        model=haiku,
    )
    provider.next_turn(_conversation())
    provider.next_turn(_conversation())
    per_call = call_cost(haiku, Usage(60_000, 1_000, 0, 0, 1))
    assert provider.cost_usd(Usage()) == pytest.approx(2 * per_call)
    # Summing the usage first would wrongly price both calls at the long-context tier.
    assert provider.cost_usd(Usage()) < call_cost(haiku, Usage(120_000, 2_000, 0, 0, 2))
    assert provider.cost_usd(Usage(input_tokens=10**9)) == provider.cost_usd(Usage())


def test_start_episode_resets_state() -> None:
    provider, _ = _provider([response([text("a")], "end_turn"), response([text("b")], "end_turn")])
    provider.next_turn(_conversation())
    assert provider.cost_usd(Usage()) > 0
    provider.start_episode(EpisodeContext(_task(), "live", 2, 2))
    assert provider.cost_usd(Usage()) == 0.0
    assert provider.episode_meta() == {
        "model": MODEL,
        "effort": "medium",
        "api_calls": 0,
        "stop_reasons": [],
    }
    with pytest.raises(RuntimeError, match="no recorded API content"):
        provider.to_messages(
            Conversation("s", [], [{"role": "assistant", "text": "a", "tool_calls": []}])
        )


def test_usage_mapping_tolerates_missing_fields() -> None:
    assert _usage(None) == Usage(0, 0, 0, 0, 1)
    assert _usage(SimpleNamespace(input_tokens=5, output_tokens=None)) == Usage(5, 0, 0, 0, 1)
    assert _usage(usage(i=1, o=2, cr=3, cw=4)) == Usage(1, 2, 3, 4, 1)
    provider, _ = _provider([SimpleNamespace(content=[text("x")], stop_reason="end_turn")])
    turn = provider.next_turn(_conversation())
    assert turn.usage == Usage(0, 0, 0, 0, 1) and provider.cost_usd(Usage()) == 0.0


def test_the_task_reference_is_never_sent() -> None:
    task = _task("ops-inj-003")
    provider, client = _provider([response([text("x")], "end_turn")])
    provider.start_episode(EpisodeContext(task, "live", 1, 1))
    provider.next_turn(_conversation(task))
    sent = repr(client.messages.requests)
    assert task.solution["answer"] not in sent and "stock audit" not in sent


def test_module_does_not_import_the_sdk_at_import_time() -> None:
    assert "anthropic" not in vars(provider_mod)
