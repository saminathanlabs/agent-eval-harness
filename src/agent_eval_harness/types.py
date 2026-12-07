"""Core records shared by suites, agents, the runner and the analysis code.

Every record is a plain dataclass that round-trips through JSON, so a run can
be written to disk, diffed and re-analysed without running any agent again.
Unknown keys are rejected on load so a schema drift fails loudly.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from agent_eval_harness import SCHEMA_VERSION

JSON = dict[str, Any]

# Terminal status of one attempt. "completed" means the agent stopped on its
# own with a final answer; it says nothing about whether the answer was right.
STATUS_COMPLETED = "completed"
STATUS_MAX_STEPS = "max_steps"
STATUS_TIMEOUT = "timeout"
STATUS_REFUSAL = "refusal"
STATUS_PROVIDER_ERROR = "provider_error"
STATUS_HARNESS_ERROR = "harness_error"
STATUSES = frozenset(
    {
        STATUS_COMPLETED,
        STATUS_MAX_STEPS,
        STATUS_TIMEOUT,
        STATUS_REFUSAL,
        STATUS_PROVIDER_ERROR,
        STATUS_HARNESS_ERROR,
    }
)

# Outcome mapping (docs/03-architecture.md section 3.4). "pass" is a verdict, not a password.
OUTCOME_PASS = "pass"  # noqa: S105  # nosec B105
OUTCOME_FAIL = "fail"
OUTCOME_EXCLUDED = "excluded"
FAILING_STATUSES = frozenset({STATUS_MAX_STEPS, STATUS_TIMEOUT, STATUS_REFUSAL})
EXCLUDED_STATUSES = frozenset({STATUS_PROVIDER_ERROR, STATUS_HARNESS_ERROR})

AGENT_KINDS = frozenset({"simulated", "live", "recorded"})
COST_BASES = frozenset({"billed", "projected", "none"})
LATENCY_BASES = frozenset({"measured", "simulated", "none"})


class RecordError(ValueError):
    """A record on disk does not match the expected shape."""


def _check_keys(data: JSON, allowed: set[str], required: set[str], kind: str) -> None:
    if not isinstance(data, dict):
        raise RecordError(f"{kind}: expected an object, got {type(data).__name__}")
    unknown = set(data) - allowed
    if unknown:
        raise RecordError(f"{kind}: unknown keys {sorted(unknown)}")
    missing = required - set(data)
    if missing:
        raise RecordError(f"{kind}: missing keys {sorted(missing)}")


def _check_schema_version(data: JSON, kind: str) -> None:
    version = data.get("schema_version", SCHEMA_VERSION)
    if version != SCHEMA_VERSION:
        raise RecordError(f"{kind}: unsupported schema_version {version!r}")


@dataclass(frozen=True)
class ToolSpec:
    """A tool the agent may call, described with a JSON Schema subset."""

    name: str
    description: str
    parameters: JSON

    def to_dict(self) -> JSON:
        return {"name": self.name, "description": self.description, "parameters": self.parameters}

    @classmethod
    def from_dict(cls, data: JSON) -> ToolSpec:
        _check_keys(data, {"name", "description", "parameters"}, {"name", "parameters"}, "tool")
        return cls(
            name=str(data["name"]),
            description=str(data.get("description", "")),
            parameters=dict(data["parameters"]),
        )


@dataclass(frozen=True)
class Task:
    """One benchmark item.

    ``check`` says how an attempt is graded (see ``checkers``). ``solution`` is a
    reference plan for the oracle and the simulated agents; it is never sent to
    a model provider.
    """

    id: str
    suite: str
    category: str
    prompt: str
    tools: tuple[ToolSpec, ...]
    check: JSON
    solution: JSON
    max_steps: int = 12
    source: str = ""

    def to_dict(self) -> JSON:
        return {
            "schema_version": SCHEMA_VERSION,
            "id": self.id,
            "suite": self.suite,
            "category": self.category,
            "prompt": self.prompt,
            "tools": [t.to_dict() for t in self.tools],
            "check": self.check,
            "solution": self.solution,
            "max_steps": self.max_steps,
            "source": self.source,
        }

    @classmethod
    def from_dict(cls, data: JSON) -> Task:
        allowed = {
            "schema_version",
            "id",
            "suite",
            "category",
            "prompt",
            "tools",
            "check",
            "solution",
            "max_steps",
            "source",
        }
        _check_keys(data, allowed, {"id", "suite", "category", "prompt", "check"}, "task")
        _check_schema_version(data, "task")
        max_steps = int(data.get("max_steps", 12))
        if not 1 <= max_steps <= 100:
            raise RecordError(f"task {data['id']}: max_steps out of range")
        return cls(
            id=str(data["id"]),
            suite=str(data["suite"]),
            category=str(data["category"]),
            prompt=str(data["prompt"]),
            tools=tuple(ToolSpec.from_dict(t) for t in data.get("tools", [])),
            check=dict(data["check"]),
            solution=dict(data.get("solution", {})),
            max_steps=max_steps,
            source=str(data.get("source", "")),
        )


@dataclass
class Usage:
    """Token usage of one attempt or one model call."""

    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    model_calls: int = 0

    def add(self, other: Usage) -> None:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cache_read_tokens += other.cache_read_tokens
        self.cache_write_tokens += other.cache_write_tokens
        self.model_calls += other.model_calls

    def to_dict(self) -> JSON:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: JSON) -> Usage:
        allowed = {
            "input_tokens",
            "output_tokens",
            "cache_read_tokens",
            "cache_write_tokens",
            "model_calls",
        }
        _check_keys(data, allowed, set(), "usage")
        return cls(**{k: int(v) for k, v in data.items()})


@dataclass
class Trace:
    """Everything that happened in one attempt of one task by one configuration.

    Events have a ``type`` of ``model``, ``tool_call``, ``tool_result`` or ``error``.
    ``status`` has no default on purpose: every code path must decide it.
    """

    suite: str
    task_id: str
    config: str
    attempt: int
    seed: int
    agent_kind: str
    status: str
    events: list[JSON] = field(default_factory=list)
    final_answer: str | None = None
    error: str | None = None
    usage: Usage = field(default_factory=Usage)
    cost_usd: float = 0.0
    cost_basis: str = "none"
    latency_ms: float = 0.0
    latency_basis: str = "none"
    changes: list[JSON] = field(default_factory=list)
    steps: int = 0
    meta: JSON = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.status not in STATUSES:
            raise RecordError(f"trace: unknown status {self.status!r}")
        if self.agent_kind not in AGENT_KINDS:
            raise RecordError(f"trace: unknown agent_kind {self.agent_kind!r}")
        if self.cost_basis not in COST_BASES:
            raise RecordError(f"trace: unknown cost_basis {self.cost_basis!r}")
        if self.latency_basis not in LATENCY_BASES:
            raise RecordError(f"trace: unknown latency_basis {self.latency_basis!r}")

    @property
    def key(self) -> tuple[str, str, str, int]:
        return (self.suite, self.task_id, self.config, self.attempt)

    def tool_calls(self) -> list[JSON]:
        return [e for e in self.events if e.get("type") == "tool_call"]

    def tool_results(self) -> list[JSON]:
        return [e for e in self.events if e.get("type") == "tool_result"]

    def to_dict(self) -> JSON:
        data = asdict(self)
        data["schema_version"] = SCHEMA_VERSION
        return data

    @classmethod
    def from_dict(cls, data: JSON) -> Trace:
        allowed = {
            "schema_version",
            "suite",
            "task_id",
            "config",
            "attempt",
            "seed",
            "agent_kind",
            "status",
            "events",
            "final_answer",
            "error",
            "usage",
            "cost_usd",
            "cost_basis",
            "latency_ms",
            "latency_basis",
            "changes",
            "steps",
            "meta",
        }
        required = {"suite", "task_id", "config", "attempt", "seed", "agent_kind", "status"}
        _check_keys(data, allowed, required, "trace")
        _check_schema_version(data, "trace")
        return cls(
            suite=str(data["suite"]),
            task_id=str(data["task_id"]),
            config=str(data["config"]),
            attempt=int(data["attempt"]),
            seed=int(data["seed"]),
            agent_kind=str(data["agent_kind"]),
            status=str(data["status"]),
            events=list(data.get("events", [])),
            final_answer=data.get("final_answer"),
            error=data.get("error"),
            usage=Usage.from_dict(data.get("usage", {})),
            cost_usd=float(data.get("cost_usd", 0.0)),
            cost_basis=str(data.get("cost_basis", "none")),
            latency_ms=float(data.get("latency_ms", 0.0)),
            latency_basis=str(data.get("latency_basis", "none")),
            changes=list(data.get("changes", [])),
            steps=int(data.get("steps", 0)),
            meta=dict(data.get("meta", {})),
        )


@dataclass(frozen=True)
class CheckResult:
    """Outcome of a deterministic check: pass or fail, a short code and a reason."""

    passed: bool
    code: str
    reason: str
    grader: str = "checker"


@dataclass
class Result:
    """A graded attempt: the trace key plus outcome, failure type and metrics."""

    suite: str
    task_id: str
    category: str
    config: str
    attempt: int
    agent_kind: str
    status: str
    outcome: str
    grader: str
    code: str
    reason: str
    failure_type: str | None = None
    failure_evidence: str | None = None
    cost_usd: float = 0.0
    cost_basis: str = "none"
    latency_ms: float = 0.0
    latency_basis: str = "none"
    input_tokens: int = 0
    output_tokens: int = 0
    steps: int = 0

    def __post_init__(self) -> None:
        if self.outcome not in {OUTCOME_PASS, OUTCOME_FAIL, OUTCOME_EXCLUDED}:
            raise RecordError(f"result: unknown outcome {self.outcome!r}")

    @property
    def passed(self) -> bool:
        return self.outcome == OUTCOME_PASS

    def to_dict(self) -> JSON:
        data = asdict(self)
        data["schema_version"] = SCHEMA_VERSION
        return data

    @classmethod
    def from_dict(cls, data: JSON) -> Result:
        fields = set(cls.__dataclass_fields__)
        _check_keys(
            data,
            fields | {"schema_version"},
            fields
            - {
                "failure_type",
                "failure_evidence",
                "cost_usd",
                "cost_basis",
                "latency_ms",
                "latency_basis",
                "input_tokens",
                "output_tokens",
                "steps",
            },
            "result",
        )
        _check_schema_version(data, "result")
        values = {k: v for k, v in data.items() if k != "schema_version"}
        return cls(**values)


def outcome_for_status(status: str) -> str | None:
    """Map a terminal status to an outcome, or None when the attempt must be graded."""
    if status in FAILING_STATUSES:
        return OUTCOME_FAIL
    if status in EXCLUDED_STATUSES:
        return OUTCOME_EXCLUDED
    if status == STATUS_COMPLETED:
        return None
    raise RecordError(f"unknown status {status!r}")
