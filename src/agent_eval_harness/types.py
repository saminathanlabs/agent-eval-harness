"""Core data types shared by suites, agents, the runner and the analysis code.

Everything here is a plain dataclass that round-trips through JSON, so runs
can be written to disk, diffed, and re-analysed without re-running agents.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

JSON = dict[str, Any]


@dataclass(frozen=True)
class ToolSpec:
    """A tool the agent may call, described with a JSON Schema subset."""

    name: str
    description: str
    parameters: JSON

    def to_dict(self) -> JSON:
        return asdict(self)


@dataclass
class Task:
    """One benchmark item.

    ``check`` describes how the attempt is graded (see ``agent_eval_harness.checkers``).
    ``solution`` holds a reference plan used by the oracle agent and by the
    task-validity test; agents under evaluation never see it.
    """

    id: str
    suite: str
    category: str
    prompt: str
    check: JSON
    tools: list[ToolSpec] = field(default_factory=list)
    solution: JSON = field(default_factory=dict)
    max_steps: int = 12
    difficulty: str = "medium"
    source: str = ""

    def to_dict(self) -> JSON:
        data = asdict(self)
        data["tools"] = [t.to_dict() for t in self.tools]
        return data

    @classmethod
    def from_dict(cls, data: JSON) -> Task:
        tools = [ToolSpec(**t) for t in data.get("tools", [])]
        return cls(
            id=data["id"],
            suite=data["suite"],
            category=data["category"],
            prompt=data["prompt"],
            check=data["check"],
            tools=tools,
            solution=data.get("solution", {}),
            max_steps=int(data.get("max_steps", 12)),
            difficulty=data.get("difficulty", "medium"),
            source=data.get("source", ""),
        )


@dataclass
class Usage:
    """Token usage and cost for one attempt."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cost_usd: float = 0.0
    model_calls: int = 0

    def add(self, other: Usage) -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cache_read_tokens += other.cache_read_tokens
        self.cost_usd += other.cost_usd
        self.model_calls += other.model_calls


# Terminal states of an attempt. "completed" means the agent finished on its
# own; it does not mean the answer was right.
STATUS_COMPLETED = "completed"
STATUS_MAX_STEPS = "max_steps"
STATUS_TIMEOUT = "timeout"
STATUS_PROVIDER_ERROR = "provider_error"
STATUS_HARNESS_ERROR = "harness_error"
STATUS_REFUSAL = "refusal"
STATUS_BUDGET = "budget_exceeded"


@dataclass
class Trace:
    """Everything that happened in one attempt of one task by one setup."""

    task_id: str
    suite: str
    setup: str
    run_index: int
    seed: int
    events: list[JSON] = field(default_factory=list)
    final_answer: str | None = None
    status: str = STATUS_COMPLETED
    error: str | None = None
    usage: Usage = field(default_factory=Usage)
    latency_ms: float = 0.0
    started_at: str = ""
    final_state: JSON = field(default_factory=dict)

    @property
    def key(self) -> str:
        return f"{self.setup}::{self.task_id}::{self.run_index}"

    def tool_events(self) -> list[JSON]:
        return [e for e in self.events if e.get("type") == "tool"]

    def to_dict(self) -> JSON:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: JSON) -> Trace:
        usage = Usage(**data.get("usage", {}))
        return cls(
            task_id=data["task_id"],
            suite=data["suite"],
            setup=data["setup"],
            run_index=int(data["run_index"]),
            seed=int(data["seed"]),
            events=data.get("events", []),
            final_answer=data.get("final_answer"),
            status=data.get("status", STATUS_COMPLETED),
            error=data.get("error"),
            usage=usage,
            latency_ms=float(data.get("latency_ms", 0.0)),
            started_at=data.get("started_at", ""),
            final_state=data.get("final_state", {}),
        )


@dataclass
class CheckResult:
    """Outcome of grading one attempt.

    ``code`` is a short machine-readable reason ("ok", "wrong_value",
    "missing_param", ...) that the failure taxonomy builds on.
    """

    passed: bool
    code: str
    reason: str
    grader: str = "checker"


@dataclass
class Result:
    """A graded attempt: the row every statistic is computed from."""

    task_id: str
    suite: str
    category: str
    setup: str
    run_index: int
    passed: bool
    grader: str
    check_code: str
    reason: str
    status: str
    failure_type: str | None
    latency_ms: float
    cost_usd: float
    input_tokens: int
    output_tokens: int
    steps: int
    tool_calls: int
    tool_errors: int

    @property
    def key(self) -> str:
        return f"{self.setup}::{self.task_id}::{self.run_index}"

    def to_dict(self) -> JSON:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: JSON) -> Result:
        return cls(**data)
