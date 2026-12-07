"""A provider that replays fixed turns. Used by tests and the demo."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from agent_eval_harness.providers.base import Conversation, EpisodeContext, ModelTurn
from agent_eval_harness.types import JSON, Usage

TurnSource = Sequence[ModelTurn] | Callable[[EpisodeContext], Sequence[ModelTurn]]


class ScriptedProvider:
    """Plays the given turns in order; raises if the loop asks for more."""

    agent_kind = "simulated"
    cost_basis = "none"
    latency_basis = "none"
    paid = False

    def __init__(self, turns: TurnSource, name: str = "scripted") -> None:
        self.name = name
        self._source = turns
        self._turns: list[ModelTurn] = []
        self.seen: list[Conversation] = []

    def start_episode(self, context: EpisodeContext) -> None:
        source = self._source(context) if callable(self._source) else self._source
        self._turns = list(source)

    def next_turn(self, conversation: Conversation) -> ModelTurn:
        self.seen.append(conversation)
        if not self._turns:
            raise RuntimeError("scripted provider ran out of turns")
        return self._turns.pop(0)

    def cost_usd(self, usage: Usage) -> float:
        return 0.0

    def episode_meta(self) -> JSON:
        return {}
