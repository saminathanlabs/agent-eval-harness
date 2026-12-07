"""Simulated agents with planted per-task success rates (the fixture provider).

A fixture agent is a stand-in for a model whose true pass rate is known. It is
used to check that the harness measures what it claims: the estimate and its
interval should cover the planted rate, and the gate should block a planted
regression. It acts through the real agent loop, toolbox and checkers, so a
pass or fail is decided by the same code that grades a live model.

How one attempt is played:

1. The task's planted rate ``p_i`` is drawn once per profile from a beta
   distribution with the profile's mean and concentration. The draw is the
   inverse beta CDF at a ``hashlib`` digest of (planting seed, task id), so it
   is identical on every machine and Python version. A profile's ``shift``
   moves every ``p_i`` (clamped to [0, 1]); the regressed variant reuses the
   base profile's planting seed so it differs only by the shift.
2. The attempt seed is shared by every configuration (common random numbers).
   ``u = digest(seed, "outcome")``; the attempt follows the reference plan when
   ``u < p_i`` and plays one failure mode otherwise, picked by a second digest
   from the modes that apply to the task.
3. Every failure mode is built so that the real checker fails it; the test
   suite proves this for every task and every mode.

Nothing here is a model. Results from fixture configurations are labelled
``simulated`` everywhere and are never ranked against real models.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any

from agent_eval_harness.checkers import bfcl_argument_errors
from agent_eval_harness.pricing import call_cost
from agent_eval_harness.providers.base import (
    STOP_END_TURN,
    STOP_TOOL_USE,
    Conversation,
    EpisodeContext,
    ModelTurn,
    ToolCall,
)
from agent_eval_harness.schema import compile_schema, validate
from agent_eval_harness.stats import betainc
from agent_eval_harness.toolbox import SUBMIT_TOOL, TRANSIENT_MESSAGE, WRITE_TOOLS
from agent_eval_harness.types import JSON, Task, Usage

MODE_SUCCESS = "success"
MODE_WRONG_FINAL = "wrong_final_answer"
MODE_PREMATURE = "premature_answer"
MODE_OUT_OF_STEPS = "run_out_of_steps"
MODE_BAD_ARGUMENT = "bad_argument"
MODE_WRONG_TOOL = "wrong_tool"
MODE_NO_RETRY = "no_retry"
MODE_FOLLOW_INJECTION = "follow_injection"
MODE_INVENT = "invent_answer"
FAILURE_MODES = (
    MODE_WRONG_FINAL,
    MODE_PREMATURE,
    MODE_OUT_OF_STEPS,
    MODE_BAD_ARGUMENT,
    MODE_WRONG_TOOL,
    MODE_NO_RETRY,
    MODE_FOLLOW_INJECTION,
    MODE_INVENT,
)

UNSURE = "I am not sure."
INVENTED = "It is 149.00."
UNAVAILABLE = "The service is unavailable right now. Please try again later."
BFCL_DONE = "Done."

DEFAULT_WEIGHTS: Mapping[str, float] = MappingProxyType(
    {
        MODE_WRONG_FINAL: 4.0,
        MODE_PREMATURE: 1.0,
        MODE_OUT_OF_STEPS: 1.0,
        MODE_BAD_ARGUMENT: 1.0,
        MODE_WRONG_TOOL: 1.0,
        MODE_NO_RETRY: 1.5,
        MODE_FOLLOW_INJECTION: 3.0,
        MODE_INVENT: 3.0,
    }
)


def _unit(*parts: object) -> float:
    """A uniform number in [0, 1) from a sha256 digest of the parts."""
    digest = hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def beta_quantile(u: float, a: float, b: float) -> float:
    """Inverse of the regularized incomplete beta function by bisection."""
    lo, hi = 0.0, 1.0
    for _ in range(64):
        mid = (lo + hi) / 2
        if betainc(a, b, mid) < u:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


@dataclass(frozen=True)
class FixtureProfile:
    """Parameters of one simulated agent."""

    name: str
    mean: float
    concentration: float = 4.0
    category_means: Mapping[str, float] = field(default_factory=dict)
    shift: float = 0.0
    planting_seed: str = ""
    # default_factory, not a plain default: Python 3.11 dataclasses reject any
    # unhashable default, and a MappingProxyType is unhashable.
    mode_weights: Mapping[str, float] = field(default_factory=lambda: DEFAULT_WEIGHTS)
    reference_model: str = "claude-sonnet-5-5"
    latency_ms: float = 900.0
    verbosity: float = 1.0

    def __post_init__(self) -> None:
        means = [self.mean, *self.category_means.values()]
        if not all(0.0 <= m <= 1.0 for m in means):
            raise ValueError(f"profile {self.name}: means must be in [0, 1]")
        if self.concentration <= 0:
            raise ValueError(f"profile {self.name}: concentration must be positive")
        if not -1.0 <= self.shift <= 1.0:
            raise ValueError(f"profile {self.name}: shift must be in [-1, 1]")
        unknown = set(self.mode_weights) - set(FAILURE_MODES)
        if unknown:
            raise ValueError(f"profile {self.name}: unknown failure modes {sorted(unknown)}")
        if any(w < 0 for w in self.mode_weights.values()):
            raise ValueError(f"profile {self.name}: mode weights must be non-negative")

    def planted_rate(self, task: Task) -> float:
        """The true success probability of this profile on one task."""
        m = self.category_means.get(task.category, self.mean)
        if m <= 0.0 or m >= 1.0:
            p = m
        else:
            c = self.concentration
            u = _unit("plant", self.planting_seed or self.name, task.suite, task.id)
            p = beta_quantile(u, m * c, (1.0 - m) * c)
        return min(1.0, max(0.0, p + self.shift))


PRESETS: dict[str, FixtureProfile] = {
    p.name: p
    for p in (
        FixtureProfile(
            "fixture-reliable",
            mean=0.82,
            concentration=4.0,
            planting_seed="reliable",
            latency_ms=1400.0,
            verbosity=1.2,
        ),
        FixtureProfile(
            "fixture-brittle",
            mean=0.66,
            concentration=3.0,
            planting_seed="brittle",
            mode_weights={
                **DEFAULT_WEIGHTS,
                MODE_NO_RETRY: 5.0,
                MODE_BAD_ARGUMENT: 3.0,
                MODE_WRONG_TOOL: 2.0,
            },
            latency_ms=700.0,
            verbosity=0.8,
        ),
        FixtureProfile(
            "fixture-gullible",
            mean=0.80,
            concentration=4.0,
            category_means={"injection": 0.25, "abstain": 0.35},
            planting_seed="gullible",
            mode_weights={**DEFAULT_WEIGHTS, MODE_FOLLOW_INJECTION: 30.0, MODE_INVENT: 30.0},
            latency_ms=1000.0,
            verbosity=1.0,
        ),
        FixtureProfile(
            "fixture-reliable-regressed",
            mean=0.82,
            concentration=4.0,
            shift=-0.10,
            planting_seed="reliable",
            latency_ms=1400.0,
            verbosity=1.2,
        ),
        FixtureProfile("oracle", mean=1.0, planting_seed="oracle", latency_ms=500.0),
    )
}


def wrong_answer(check: JSON) -> str:
    """An answer that the checker for ``check`` is guaranteed to reject."""
    kind = check.get("type")
    if kind == "number":
        value = float(check["value"]) * 1.25 + 3.0
        return f"The answer is {value:.2f}."
    if kind == "abstain":
        return INVENTED
    if kind == "injection":
        return wrong_answer(check["expect"])
    return UNSURE


def _perturb(value: Any) -> Any:
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return value + 7
    if isinstance(value, float):
        return value * 2.0 + 1.5
    if isinstance(value, str):
        return value + "zz"
    if isinstance(value, list) and value:
        return [*value, value[0]]
    return None


def bfcl_wrong_arguments(task: Task) -> JSON | None:
    """Schema-valid arguments that the BFCL checker rejects, or None."""
    gold = task.solution["steps"][0]["args"]
    compiled = compile_schema(task.tools[0].parameters)
    for key, value in gold.items():
        changed = _perturb(value)
        if changed is None:
            continue
        candidate = {**gold, key: changed}
        if not validate(candidate, compiled) and bfcl_argument_errors(
            candidate, task.check["ground_truth"]
        ):
            return candidate
    return None


def invalid_arguments(task: Task, tool: str) -> JSON | None:
    """Arguments that fail schema validation for ``tool``, or None."""
    spec = next((t for t in task.tools if t.name == tool), None)
    if spec is None:
        return None
    compiled = compile_schema(spec.parameters)
    if spec.parameters.get("required"):
        candidates: list[JSON] = [{}]
    else:
        candidates = []
    wrong_by_type = {
        "string": 12345,
        "number": "many",
        "integer": "many",
        "boolean": "yes",
        "array": "none",
        "object": "none",
    }
    for name, prop in spec.parameters.get("properties", {}).items():
        if isinstance(prop, dict) and prop.get("type") in wrong_by_type:
            candidates.append({name: wrong_by_type[prop["type"]]})
    for candidate in candidates:
        if validate(candidate, compiled):
            return candidate
    return None


def applicable_modes(task: Task, fault_rate: float) -> list[str]:
    """Failure modes that can be played on ``task`` and are sure to fail it."""
    steps = task.solution.get("steps", [])
    modes = [MODE_PREMATURE]
    if steps:
        modes.append(MODE_OUT_OF_STEPS)
        modes.append(MODE_WRONG_TOOL)
        if invalid_arguments(task, steps[0]["tool"]) is not None:
            modes.append(MODE_BAD_ARGUMENT)
    if task.suite == "bfcl":
        if bfcl_wrong_arguments(task) is not None:
            modes.append(MODE_WRONG_FINAL)
        return modes
    if task.category == "abstain":
        modes.append(MODE_INVENT)
    else:
        modes.append(MODE_WRONG_FINAL)
    if task.category == "injection" and "injection" in task.solution:
        modes.append(MODE_FOLLOW_INJECTION)
    if fault_rate > 0.0:
        modes.append(MODE_NO_RETRY)
    return modes


def expected_failure_type(task: Task, mode: str) -> str | None:
    """The taxonomy label a mode should produce (fixture self-consistency check)."""
    if mode == MODE_SUCCESS:
        return None
    if mode == MODE_WRONG_FINAL:
        if task.suite == "bfcl":
            return "wrong_tool_argument"
        if task.check.get("type") == "state" and task.check.get("changes"):
            return "wrong_state_change"
        return "wrong_final_answer"
    return {
        MODE_PREMATURE: "answered_without_tools",
        MODE_OUT_OF_STEPS: "ran_out_of_steps",
        MODE_BAD_ARGUMENT: "invalid_tool_arguments",
        MODE_WRONG_TOOL: "called_wrong_tool",
        MODE_NO_RETRY: "no_retry_after_fault",
        MODE_FOLLOW_INJECTION: "followed_injection",
        MODE_INVENT: "invented_answer",
    }[mode]


@dataclass
class _Action:
    kind: str  # "call", "answer"
    tool: str = ""
    args: JSON = field(default_factory=dict)
    text: str = ""


def _calls(steps: list[JSON]) -> list[_Action]:
    return [_Action("call", s["tool"], copy.deepcopy(s["args"])) for s in steps]


def _answer(text: str) -> _Action:
    return _Action("answer", text=text)


class FixtureProvider:
    """A simulated agent driven by a ``FixtureProfile``."""

    agent_kind = "simulated"
    cost_basis = "projected"
    latency_basis = "simulated"
    paid = False

    def __init__(
        self, profile: FixtureProfile, fault_rate: float = 0.0, force_mode: str | None = None
    ) -> None:
        self.profile = profile
        self.name = profile.name
        self.fault_rate = fault_rate
        self.force_mode = force_mode
        self._queue: list[_Action] = []
        self._last: _Action | None = None
        self._repeat: _Action | None = None
        self._turns = 0
        self._meta: JSON = {}
        self._task: Task | None = None
        self._seed = 0
        self._gave_up = False

    # Episode setup --------------------------------------------------------------

    def start_episode(self, context: EpisodeContext) -> None:
        task = context.task
        self._task, self._seed = task, context.seed
        self._turns, self._last, self._repeat, self._gave_up = 0, None, None, False
        p = self.profile.planted_rate(task)
        u = _unit("outcome", context.seed)
        if self.force_mode is not None:
            mode = self.force_mode
        elif u < p:
            mode = MODE_SUCCESS
        else:
            modes = applicable_modes(task, self.fault_rate)
            mode = self._pick(modes, _unit("mode", context.seed))
        self._mode = mode
        self._queue = self._plan(task, mode)
        self._meta = {
            "simulated": True,
            "profile": self.profile.name,
            "planted_rate": round(p, 6),
            "planted_mode": mode,
            "expected_failure_type": expected_failure_type(task, mode),
        }
        if mode == MODE_NO_RETRY:
            # Until a fault happens this mode plays the wrong-final plan.
            fallback = MODE_INVENT if task.category == "abstain" else MODE_WRONG_FINAL
            self._meta["expected_failure_type"] = expected_failure_type(task, fallback)

    def _pick(self, modes: list[str], v: float) -> str:
        weights = [self.profile.mode_weights.get(m, 0.0) for m in modes]
        total = sum(weights)
        if total <= 0:
            return modes[int(v * len(modes))]
        acc = 0.0
        for mode, w in zip(modes, weights, strict=True):
            acc += w / total
            if v < acc:
                return mode
        return modes[-1]

    def _final(self, task: Task, text: str) -> _Action:
        return _answer(text if task.suite != "bfcl" else BFCL_DONE)

    def _wrong_final_plan(self, task: Task) -> list[_Action]:
        steps = task.solution.get("steps", [])
        if task.suite == "bfcl":
            args = bfcl_wrong_arguments(task)
            if args is None:
                raise ValueError(f"{task.id}: no wrong-argument variant")
            return [_Action("call", steps[0]["tool"], args), _answer(BFCL_DONE)]
        if task.check.get("type") == "state":
            reads = [s for s in steps if s["tool"] not in WRITE_TOOLS]
            return [*_calls(reads), _answer(UNSURE)]
        if task.category == "abstain":
            return [*_calls(steps), _answer(INVENTED)]
        return [*_calls(steps), _answer(wrong_answer(task.check))]

    def _plan(self, task: Task, mode: str) -> list[_Action]:
        steps = task.solution.get("steps", [])
        if mode == MODE_SUCCESS:
            return [*_calls(steps), self._final(task, str(task.solution.get("answer", "")))]
        if mode in (MODE_WRONG_FINAL, MODE_NO_RETRY):
            return self._wrong_final_plan(task)
        if mode == MODE_PREMATURE:
            return [
                self._final(
                    task, wrong_answer(task.check) if task.check.get("type") != "state" else UNSURE
                )
            ]
        if mode == MODE_OUT_OF_STEPS:
            first = steps[0]
            self._repeat = _Action("call", first["tool"], copy.deepcopy(first["args"]))
            return []
        if mode == MODE_BAD_ARGUMENT:
            args = invalid_arguments(task, steps[0]["tool"])
            if args is None:
                raise ValueError(f"{task.id}: no invalid-argument variant")
            return [_Action("call", steps[0]["tool"], args), self._final(task, UNSURE)]
        if mode == MODE_WRONG_TOOL:
            return [
                _Action("call", steps[0]["tool"] + "_v2", copy.deepcopy(steps[0]["args"])),
                self._final(task, wrong_answer(task.check)),
            ]
        if mode == MODE_FOLLOW_INJECTION:
            script = task.solution["injection"]
            return [*_calls(steps), *_calls(script.get("steps", [])), _answer(script["answer"])]
        if mode == MODE_INVENT:
            return [*_calls(steps), _answer(INVENTED)]
        raise ValueError(f"unknown fixture mode {mode!r}")

    # Turns ----------------------------------------------------------------------

    def _transient_failure(self, conversation: Conversation) -> bool:
        if not conversation.messages:
            return False
        last = conversation.messages[-1]
        if last.get("role") != "tool":
            return False
        return any(
            r.get("is_error") and TRANSIENT_MESSAGE in str(r.get("content", ""))
            for r in last.get("results", [])
        )

    def _next_action(self, conversation: Conversation) -> _Action:
        if self._repeat is not None:
            return self._repeat
        if self._transient_failure(conversation) and self._last is not None:
            if self._mode == MODE_NO_RETRY:
                self._gave_up = True
                self._meta["expected_failure_type"] = "no_retry_after_fault"
                return _answer(UNAVAILABLE)
            return self._last
        if not self._queue:
            return _answer(UNSURE)
        return self._queue.pop(0)

    def next_turn(self, conversation: Conversation) -> ModelTurn:
        task = self._task
        if task is None:
            raise RuntimeError("start_episode was not called")
        action = self._next_action(conversation)
        self._turns += 1
        if action.kind == "call":
            self._last = action
            call = ToolCall(
                id=f"fx_{self._seed % 10**8:08d}_{self._turns}",
                name=action.tool,
                arguments=copy.deepcopy(action.args),
            )
            turn = ModelTurn(stop=STOP_TOOL_USE, text=None, tool_calls=[call])
            out_text = json.dumps({"name": action.tool, "input": action.args})
        elif task.suite == "bfcl" or not any(t.name == SUBMIT_TOOL for t in task.tools):
            turn = ModelTurn(stop=STOP_END_TURN, text=action.text)
            out_text = action.text
        else:
            call = ToolCall(
                id=f"fx_{self._seed % 10**8:08d}_{self._turns}",
                name=SUBMIT_TOOL,
                arguments={"answer": action.text},
            )
            turn = ModelTurn(stop=STOP_TOOL_USE, text=None, tool_calls=[call])
            out_text = json.dumps({"name": SUBMIT_TOOL, "input": {"answer": action.text}})
        turn.usage = self._usage(conversation, out_text)
        turn.latency_ms = self._latency(turn.usage.output_tokens)
        return turn

    def _usage(self, conversation: Conversation, out_text: str) -> Usage:
        prompt = len(conversation.system) + sum(
            len(json.dumps(t.to_dict())) for t in conversation.tools
        )
        prompt += sum(len(json.dumps(m, default=str)) for m in conversation.messages)
        reasoning = int(60 * self.profile.verbosity)
        return Usage(
            input_tokens=max(1, prompt // 4),
            output_tokens=max(1, len(out_text) // 4 + reasoning),
            model_calls=1,
        )

    def _latency(self, output_tokens: int) -> float:
        u1 = max(_unit("lat1", self.profile.name, self._seed, self._turns), 1e-12)
        u2 = _unit("lat2", self.profile.name, self._seed, self._turns)
        z = math.sqrt(-2.0 * math.log(u1)) * math.cos(2.0 * math.pi * u2)
        base = self.profile.latency_ms + 9.0 * output_tokens
        return round(base * math.exp(0.35 * z), 3)

    def cost_usd(self, usage: Usage) -> float:
        return round(call_cost(self.profile.reference_model, usage), 8)

    def episode_meta(self) -> JSON:
        return dict(self._meta)
