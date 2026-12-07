"""Provider interface shared by the agent loop.

A provider turns the conversation so far into one model turn. The loop owns
tool execution, step limits and deadlines, so every provider is graded by the
same rules. Conversations use a neutral message format:

* ``{"role": "user", "content": str}``
* ``{"role": "assistant", "text": str | None, "tool_calls": [ToolCall...]}``
* ``{"role": "tool", "results": [{"id", "name", "content", "is_error"}]}``
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from agent_eval_harness.types import JSON, Task, ToolSpec, Usage

STOP_TOOL_USE = "tool_use"
STOP_END_TURN = "end_turn"
STOP_MAX_TOKENS = "max_tokens"
STOP_REFUSAL = "refusal"
STOP_ERROR = "error"


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: Any


@dataclass
class ModelTurn:
    stop: str
    text: str | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    latency_ms: float = 0.0
    error: str | None = None


@dataclass(frozen=True)
class EpisodeContext:
    """What a provider may know about the episode it is about to play.

    ``task`` is visible only to simulated providers (``fixture``), which need the
    reference plan to act out a planted success or failure. Live providers get
    the prompt and tool specs through ``Conversation`` and never read ``task``.
    """

    task: Task
    config: str
    attempt: int
    seed: int


@dataclass
class Conversation:
    system: str
    tools: list[ToolSpec]
    messages: list[JSON] = field(default_factory=list)


class Provider(Protocol):
    name: str
    agent_kind: str
    cost_basis: str
    latency_basis: str
    paid: bool

    def start_episode(self, context: EpisodeContext) -> None: ...

    def next_turn(self, conversation: Conversation) -> ModelTurn: ...

    def cost_usd(self, usage: Usage) -> float: ...

    def episode_meta(self) -> JSON:
        """Facts about the last episode worth keeping in the trace (may be empty)."""
        ...
