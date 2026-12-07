"""Live Claude adapter (official ``anthropic`` SDK, manual tool loop).

This provider is built and tested against SDK-shaped fakes; this repository has
never run it against the live API, because no paid call was allowed. It is
only constructed when a config opts in (``allow_paid: true`` and a budget) and
``ANTHROPIC_API_KEY`` or another SDK credential is present; see ``runner``.

Rules it follows (Claude API Python reference, ``tool-use.md``):

* Every ``tool_result`` for one assistant turn goes back in one user message,
  each with the matching ``tool_use_id`` and ``is_error`` when the tool failed.
* The assistant turn is sent back exactly as returned (``response.content``),
  so thinking blocks stay attached to the tool calls they produced.
* ``pause_turn`` is continued by re-sending the paused turn; ``max_tokens`` and
  ``refusal`` end the attempt (a truncated tool input is never executed).
* Effort is explicit (``output_config.effort``). There is no temperature,
  prefill or forced tool choice: Claude 5.5 models reject forced tool choice.
* Cost is list price from ``pricing.json`` per call, so long-context tiers are
  decided per request, the way the API bills them.
"""

from __future__ import annotations

import time
from typing import Any

from agent_eval_harness.pricing import PriceTable, call_cost, load_prices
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
from agent_eval_harness.types import JSON, ToolSpec, Usage

MAX_PAUSE_CONTINUES = 2


def tool_param(spec: ToolSpec) -> JSON:
    return {"name": spec.name, "description": spec.description, "input_schema": spec.parameters}


def _usage(raw: Any) -> Usage:
    return Usage(
        input_tokens=int(getattr(raw, "input_tokens", 0) or 0),
        output_tokens=int(getattr(raw, "output_tokens", 0) or 0),
        cache_read_tokens=int(getattr(raw, "cache_read_input_tokens", 0) or 0),
        cache_write_tokens=int(getattr(raw, "cache_creation_input_tokens", 0) or 0),
        model_calls=1,
    )


class AnthropicProvider:
    agent_kind = "live"
    # Must be one of types.COST_BASES: live calls are billed (priced here at list price).
    cost_basis = "billed"
    latency_basis = "measured"
    paid = True

    def __init__(
        self,
        model: str,
        effort: str,
        max_tokens: int = 4096,
        client: Any | None = None,
        prices: PriceTable | None = None,
    ) -> None:
        self.name = model
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self._prices = prices or load_prices()
        self._prices.price(model)  # fail early on a model with no pinned price
        if client is None:
            import anthropic  # noqa: PLC0415 - optional extra, imported only for live runs

            client = anthropic.Anthropic()
        self._client: Any = client
        self._raw_turns: list[Any] = []
        self._cost = 0.0
        self._calls = 0
        self._stop_reasons: list[str] = []

    # Provider protocol ----------------------------------------------------------------------
    def start_episode(self, context: EpisodeContext) -> None:
        del context  # a live model sees only the conversation, never the task's reference
        self._raw_turns = []
        self._cost = 0.0
        self._calls = 0
        self._stop_reasons = []

    def cost_usd(self, usage: Usage) -> float:
        del usage  # summed per call in next_turn, because price tiers are per request
        return round(self._cost, 8)

    def episode_meta(self) -> JSON:
        return {
            "model": self.model,
            "effort": self.effort,
            "api_calls": self._calls,
            "stop_reasons": list(self._stop_reasons),
        }

    def to_messages(self, conversation: Conversation) -> list[JSON]:
        """Neutral conversation to Messages API format (assistant turns sent back verbatim)."""
        out: list[JSON] = []
        assistant_index = 0
        for message in conversation.messages:
            role = message["role"]
            if role == "user":
                out.append({"role": "user", "content": message["content"]})
            elif role == "assistant":
                if assistant_index >= len(self._raw_turns):
                    raise RuntimeError("assistant turn has no recorded API content")
                out.append({"role": "assistant", "content": self._raw_turns[assistant_index]})
                assistant_index += 1
            elif role == "tool":
                out.append(
                    {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": r["id"],
                                "content": r["content"],
                                **({"is_error": True} if r["is_error"] else {}),
                            }
                            for r in message["results"]
                        ],
                    }
                )
            else:
                raise RuntimeError(f"unknown message role {role!r}")
        return out

    def _create(self, conversation: Conversation, messages: list[JSON]) -> Any:
        return self._client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=conversation.system,
            tools=[tool_param(t) for t in conversation.tools],
            messages=messages,
            thinking={"type": "adaptive"},
            output_config={"effort": self.effort},
        )

    def next_turn(self, conversation: Conversation) -> ModelTurn:
        messages = self.to_messages(conversation)
        usage = Usage()
        latency = 0.0
        paused: list[Any] = []
        for _ in range(MAX_PAUSE_CONTINUES + 1):
            started = time.perf_counter()
            response = self._create(conversation, messages)
            latency += (time.perf_counter() - started) * 1000.0
            call_usage = _usage(getattr(response, "usage", None))
            usage.add(call_usage)
            self._cost += call_cost(self.model, call_usage, self._prices)
            self._calls += 1
            stop = str(getattr(response, "stop_reason", ""))
            self._stop_reasons.append(stop)
            if stop != "pause_turn":
                break
            paused.extend(response.content)
            messages = [*messages, {"role": "assistant", "content": response.content}]
        else:
            return ModelTurn(
                STOP_ERROR,
                usage=usage,
                latency_ms=latency,
                error="pause_turn repeated without finishing",
            )

        content = [*paused, *response.content]
        text = "".join(b.text for b in content if getattr(b, "type", "") == "text") or None
        calls = [
            ToolCall(b.id, b.name, b.input) for b in content if getattr(b, "type", "") == "tool_use"
        ]
        if stop == "max_tokens":
            return ModelTurn(STOP_MAX_TOKENS, text=text, usage=usage, latency_ms=latency)
        if stop == "refusal":
            return ModelTurn(STOP_REFUSAL, text=text, usage=usage, latency_ms=latency)
        if stop in {"end_turn", "stop_sequence"} or (stop == "tool_use" and calls):
            self._raw_turns.append(content)
            return ModelTurn(
                STOP_TOOL_USE if calls else STOP_END_TURN,
                text=text,
                tool_calls=calls,
                usage=usage,
                latency_ms=latency,
            )
        return ModelTurn(
            STOP_ERROR,
            text=text,
            usage=usage,
            latency_ms=latency,
            error=f"unexpected stop_reason {stop!r}",
        )
