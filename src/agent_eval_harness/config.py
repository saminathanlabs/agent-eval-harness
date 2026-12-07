"""Run configuration: YAML (``yaml.safe_load`` only) to typed, validated objects.

Unknown keys are rejected, so a typo fails loudly instead of silently changing
a run. A few settings can be overridden from the environment (twelve-factor
style): ``AEH_OUTPUT_DIR``, ``AEH_CONCURRENCY``, ``AEH_BUDGET_USD``,
``AEH_ATTEMPTS`` and ``AEH_ALLOW_PAID``. Secrets are never read from the file:
provider keys come only from the environment, read by the provider itself.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import yaml

from agent_eval_harness.suites import SUITES

PROVIDERS = frozenset({"fixture", "anthropic", "oracle"})
JUDGES = frozenset({"none", "anthropic"})
EFFORTS = frozenset({"low", "medium", "high", "xhigh", "max"})
_NAME_CHARS = set("abcdefghijklmnopqrstuvwxyz0123456789-_.")


class ConfigError(ValueError):
    """The configuration is invalid."""


@dataclass(frozen=True)
class AgentConfig:
    name: str
    provider: str
    profile: str | None = None
    model: str | None = None
    effort: str | None = None
    max_tokens: int = 4096
    label: str = ""


@dataclass(frozen=True)
class JudgeConfig:
    kind: str = "none"
    model: str | None = None
    effort: str = "low"


@dataclass(frozen=True)
class RunConfig:
    name: str
    agents: tuple[AgentConfig, ...]
    suites: tuple[str, ...] = ("ops", "bfcl")
    attempts: int = 5
    seed: int = 20261207
    fault_rate: float = 0.1
    deadline_s: float = 120.0
    concurrency: int = 4
    budget_usd: float = 0.0
    allow_paid: bool = False
    output_dir: str = "runs/latest"
    max_input_tokens_per_call: int = 20000
    judge: JudgeConfig = field(default_factory=JudgeConfig)

    @property
    def paid(self) -> bool:
        return any(a.provider == "anthropic" for a in self.agents) or self.judge.kind != "none"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def result_hash(self) -> str:
        """Hash of every setting that can change results (not paths or concurrency)."""
        data = self.to_dict()
        for key in ("output_dir", "concurrency", "budget_usd", "allow_paid"):
            data.pop(key)
        text = json.dumps(data, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _keys(data: Mapping[str, Any], allowed: set[str], required: set[str], where: str) -> None:
    if not isinstance(data, Mapping):
        raise ConfigError(f"{where}: expected a mapping")
    unknown = set(data) - allowed
    if unknown:
        raise ConfigError(f"{where}: unknown keys {sorted(unknown)}")
    missing = required - set(data)
    if missing:
        raise ConfigError(f"{where}: missing keys {sorted(missing)}")


def _name(value: Any, where: str) -> str:
    text = str(value)
    if not text or len(text) > 64 or not set(text) <= _NAME_CHARS:
        raise ConfigError(f"{where}: names use a-z, 0-9, '-', '_' and '.', up to 64 characters")
    return text


def _agent(data: Mapping[str, Any], index: int) -> AgentConfig:
    where = f"agents[{index}]"
    _keys(
        data,
        {"name", "provider", "profile", "model", "effort", "max_tokens", "label"},
        {"name", "provider"},
        where,
    )
    provider = str(data["provider"])
    if provider not in PROVIDERS:
        raise ConfigError(f"{where}: provider must be one of {sorted(PROVIDERS)}")
    try:
        max_tokens = int(data.get("max_tokens", 4096))
    except (TypeError, ValueError):
        raise ConfigError(f"{where}: max_tokens must be an integer") from None
    agent = AgentConfig(
        name=_name(data["name"], where),
        provider=provider,
        profile=data.get("profile"),
        model=data.get("model"),
        effort=data.get("effort"),
        max_tokens=max_tokens,
        label=str(data.get("label", "")),
    )
    if provider == "fixture" and not agent.profile:
        raise ConfigError(f"{where}: a fixture agent needs a profile")
    if provider == "anthropic":
        if not agent.model:
            raise ConfigError(f"{where}: an anthropic agent needs a model")
        if agent.effort not in EFFORTS:
            raise ConfigError(f"{where}: effort must be set explicitly, one of {sorted(EFFORTS)}")
    if not 256 <= agent.max_tokens <= 64000:
        raise ConfigError(f"{where}: max_tokens out of range")
    return agent


def parse_config(data: Any, env: Mapping[str, str] | None = None) -> RunConfig:
    env = os.environ if env is None else env
    _keys(
        data,
        {
            "schema_version",
            "name",
            "agents",
            "suites",
            "attempts",
            "seed",
            "fault_rate",
            "deadline_s",
            "concurrency",
            "budget_usd",
            "allow_paid",
            "output_dir",
            "max_input_tokens_per_call",
            "judge",
        },
        {"schema_version", "name", "agents"},
        "config",
    )
    if data["schema_version"] != 1:
        raise ConfigError("config: unsupported schema_version")
    agents_raw = data["agents"]
    if not isinstance(agents_raw, list) or not agents_raw:
        raise ConfigError("config: agents must be a non-empty list")
    agents = tuple(_agent(a, i) for i, a in enumerate(agents_raw))
    if len({a.name for a in agents}) != len(agents):
        raise ConfigError("config: agent names must be unique")
    suites_raw = data.get("suites", ["ops", "bfcl"])
    if not isinstance(suites_raw, list):
        raise ConfigError("config: suites must be a list")
    suites = tuple(str(s) for s in suites_raw)
    unknown = set(suites) - set(SUITES)
    if unknown or not suites:
        raise ConfigError(f"config: unknown suites {sorted(unknown)}")
    judge_raw = data.get("judge", {"kind": "none"})
    _keys(judge_raw, {"kind", "model", "effort"}, {"kind"}, "judge")
    judge = JudgeConfig(
        kind=str(judge_raw["kind"]),
        model=judge_raw.get("model"),
        effort=str(judge_raw.get("effort", "low")),
    )
    if judge.kind not in JUDGES:
        raise ConfigError(f"judge: kind must be one of {sorted(JUDGES)}")
    if judge.kind == "anthropic" and not judge.model:
        raise ConfigError("judge: an anthropic judge needs a model")

    # allow_paid must be a real boolean: bool("false") is True, which would opt in to spend.
    if not isinstance(data.get("allow_paid", False), bool):
        raise ConfigError("config: allow_paid must be true or false")
    try:
        values: dict[str, Any] = {
            "attempts": int(data.get("attempts", 5)),
            "seed": int(data.get("seed", 20261207)),
            "fault_rate": float(data.get("fault_rate", 0.1)),
            "deadline_s": float(data.get("deadline_s", 120.0)),
            "concurrency": int(data.get("concurrency", 4)),
            "budget_usd": float(data.get("budget_usd", 0.0)),
            "allow_paid": data.get("allow_paid", False),
            "output_dir": str(data.get("output_dir", f"runs/{data['name']}")),
            "max_input_tokens_per_call": int(data.get("max_input_tokens_per_call", 20000)),
        }
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"config: a setting has the wrong type ({exc})") from None
    overrides = {
        "AEH_OUTPUT_DIR": ("output_dir", str),
        "AEH_CONCURRENCY": ("concurrency", int),
        "AEH_BUDGET_USD": ("budget_usd", float),
        "AEH_ATTEMPTS": ("attempts", int),
    }
    for var, (key, cast) in overrides.items():
        if env.get(var):
            try:
                values[key] = cast(env[var])
            except ValueError:
                raise ConfigError(f"{var}: not a valid {cast.__name__}") from None
    if env.get("AEH_ALLOW_PAID"):
        values["allow_paid"] = env["AEH_ALLOW_PAID"].strip().lower() in {"1", "true", "yes"}

    config = RunConfig(
        name=_name(data["name"], "config"), agents=agents, suites=suites, judge=judge, **values
    )
    if not 1 <= config.attempts <= 50:
        raise ConfigError("attempts must be between 1 and 50")
    if not 0.0 <= config.fault_rate < 1.0:
        raise ConfigError("fault_rate must be in [0, 1)")
    if not 1 <= config.concurrency <= 64:
        raise ConfigError("concurrency must be between 1 and 64")
    # NaN compares false with everything, so a NaN budget would never run out.
    if not math.isfinite(config.budget_usd) or config.budget_usd < 0 or not config.deadline_s > 0:
        raise ConfigError("budget_usd must be a finite number >= 0 and deadline_s > 0")
    return config


def load_config(path: str | Path, env: Mapping[str, str] | None = None) -> RunConfig:
    text = Path(path).read_text(encoding="utf-8")
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: not valid YAML ({exc})") from None
    return parse_config(data, env)
