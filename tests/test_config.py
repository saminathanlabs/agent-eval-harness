"""Run configuration: shipped configs load; invalid input fails loudly; env overrides."""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import pytest

from agent_eval_harness.config import (
    AgentConfig,
    ConfigError,
    JudgeConfig,
    RunConfig,
    load_config,
    parse_config,
)

REPO = Path(__file__).resolve().parents[1]
CONFIG_FILES = sorted((REPO / "configs").glob("*.yaml"))

BASE: dict[str, Any] = {
    "schema_version": 1,
    "name": "demo",
    "agents": [{"name": "a", "provider": "fixture", "profile": "fixture-reliable"}],
}


def _with(**changes: Any) -> dict[str, Any]:
    data = copy.deepcopy(BASE)
    data.update(changes)
    return data


def _agent(**fields: Any) -> dict[str, Any]:
    return _with(agents=[{"name": "a", **fields}])


def test_there_are_shipped_configs() -> None:
    assert {p.name for p in CONFIG_FILES} >= {
        "fixtures.yaml",
        "gate-noop.yaml",
        "gate-regressed.yaml",
        "live-anthropic.yaml",
    }


@pytest.mark.parametrize("path", CONFIG_FILES, ids=lambda p: p.name)
def test_shipped_configs_load(path: Path) -> None:
    config = load_config(path, env={})
    assert isinstance(config, RunConfig)
    assert config.agents and config.suites == ("ops", "bfcl")
    assert config.output_dir.startswith("runs/")
    if path.name == "live-anthropic.yaml":
        assert config.paid and not config.allow_paid and config.budget_usd == 0.0
        assert {a.model for a in config.agents} == {
            "claude-opus-5-5",
            "claude-sonnet-5-5",
            "claude-haiku-5-5",
        }
        assert all(a.effort == "medium" for a in config.agents)
    else:
        assert not config.paid


def test_defaults() -> None:
    config = parse_config(copy.deepcopy(BASE), env={})
    assert config.attempts == 5 and config.seed == 20261207 and config.fault_rate == 0.1
    assert config.deadline_s == 120.0 and config.concurrency == 4
    assert config.budget_usd == 0.0 and config.allow_paid is False
    assert config.output_dir == "runs/demo" and config.max_input_tokens_per_call == 20000
    assert config.judge == JudgeConfig()
    assert config.agents[0] == AgentConfig(name="a", provider="fixture", profile="fixture-reliable")


def test_result_hash_ignores_paths_concurrency_and_budget() -> None:
    a = parse_config(_with(output_dir="x", concurrency=1, budget_usd=1.0), env={})
    b = parse_config(_with(output_dir="y", concurrency=8, budget_usd=9.0, allow_paid=True), env={})
    assert a.result_hash() == b.result_hash()
    assert a.result_hash() != parse_config(_with(seed=1), env={}).result_hash()
    assert a.result_hash() != parse_config(_with(attempts=2), env={}).result_hash()


def test_invalid_yaml(tmp_path: Path) -> None:
    path = tmp_path / "bad.yaml"
    path.write_text("schema_version: 1\nname: [unclosed\n", "utf-8")
    with pytest.raises(ConfigError, match="not valid YAML"):
        load_config(path, env={})


@pytest.mark.parametrize("text", ["", "- a\n- b\n", "just text\n", "42\n"])
def test_yaml_that_is_not_a_mapping(tmp_path: Path, text: str) -> None:
    path = tmp_path / "c.yaml"
    path.write_text(text, "utf-8")
    with pytest.raises(ConfigError, match="expected a mapping"):
        load_config(path, env={})


def test_yaml_is_loaded_safely(tmp_path: Path) -> None:
    path = tmp_path / "c.yaml"
    path.write_text("!!python/object/apply:os.system ['true']\n", "utf-8")
    with pytest.raises(ConfigError, match="not valid YAML"):
        load_config(path, env={})


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "nope.yaml", env={})


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (_with(atempts=3), "unknown keys"),
        ({"name": "x", "agents": BASE["agents"]}, "missing keys"),
        (_with(schema_version=2), "schema_version"),
        (_with(agents=[]), "non-empty list"),
        (_with(agents={"a": 1}), "non-empty list"),
        (_with(agents=["fixture"]), "expected a mapping"),
        (_agent(provider="fixture", profile="p", model_name="x"), "unknown keys"),
        (_agent(provider="openai"), "provider must be one of"),
        (_agent(provider="fixture"), "needs a profile"),
        (_agent(provider="anthropic", effort="low"), "needs a model"),
        (_agent(provider="anthropic", model="claude-opus-5-5"), "effort must be set"),
        (_agent(provider="anthropic", model="claude-opus-5-5", effort="extreme"), "effort"),
        (_agent(provider="oracle", max_tokens=100), "max_tokens out of range"),
        (_agent(provider="oracle", max_tokens=100_000), "max_tokens out of range"),
        (
            _with(
                agents=[{"name": "a", "provider": "oracle"}, {"name": "a", "provider": "oracle"}]
            ),
            "unique",
        ),
        (_with(name="Has Spaces"), "names use"),
        (_with(name=""), "names use"),
        (_with(name="x" * 65), "names use"),
        (_agent(name="UPPER", provider="oracle"), "names use"),
        (_with(suites=["ops", "swe"]), "unknown suites"),
        (_with(suites=[]), "unknown suites"),
        (_with(judge={"kind": "openai"}), "kind must be one of"),
        (_with(judge={"kind": "anthropic"}), "needs a model"),
        (_with(judge={"kind": "none", "temperature": 0}), "unknown keys"),
        (_with(attempts=0), "attempts"),
        (_with(attempts=51), "attempts"),
        (_with(fault_rate=1.0), "fault_rate"),
        (_with(fault_rate=-0.1), "fault_rate"),
        (_with(concurrency=0), "concurrency"),
        (_with(concurrency=65), "concurrency"),
        (_with(budget_usd=-1), "budget_usd"),
        (_with(deadline_s=0), "deadline_s"),
    ],
)
def test_invalid_configs(data: Any, message: str) -> None:
    with pytest.raises(ConfigError, match=message):
        parse_config(data, env={})


@pytest.mark.parametrize(
    "data",
    [
        _with(attempts="many"),
        _with(attempts=[1, 2]),
        _with(seed={"a": 1}),
        _with(fault_rate="high"),
        _with(deadline_s=None),
        _with(budget_usd=[5]),
        _with(max_input_tokens_per_call="lots"),
        _with(suites="ops"),
        _with(suites=5),
        _agent(provider="oracle", max_tokens="big"),
        _agent(provider="oracle", max_tokens=[1]),
    ],
)
def test_bad_types_are_config_errors(data: Any) -> None:
    with pytest.raises(ConfigError):
        parse_config(data, env={})


@pytest.mark.parametrize("value", ["false", "no", "0", 1, None])
def test_allow_paid_must_be_a_real_boolean(value: Any) -> None:
    with pytest.raises(ConfigError, match="allow_paid"):
        parse_config(_with(allow_paid=value), env={})


@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_budget_must_be_finite(value: float) -> None:
    with pytest.raises(ConfigError, match="budget_usd"):
        parse_config(_with(budget_usd=value), env={})
    with pytest.raises(ConfigError, match="budget_usd"):
        parse_config(copy.deepcopy(BASE), env={"AEH_BUDGET_USD": str(value)})


def test_nan_deadline_is_refused() -> None:
    with pytest.raises(ConfigError, match="deadline_s"):
        parse_config(_with(deadline_s=float("nan")), env={})


def test_yaml_booleans(tmp_path: Path) -> None:
    path = tmp_path / "c.yaml"
    path.write_text(
        "schema_version: 1\nname: demo\nallow_paid: yes\nagents:\n"
        "  - {name: a, provider: oracle}\n",
        "utf-8",
    )
    assert load_config(path, env={}).allow_paid is True
    path.write_text(
        "schema_version: 1\nname: demo\nallow_paid: 'false'\nagents:\n"
        "  - {name: a, provider: oracle}\n",
        "utf-8",
    )
    with pytest.raises(ConfigError, match="allow_paid"):
        load_config(path, env={})


def test_env_overrides() -> None:
    env = {
        "AEH_OUTPUT_DIR": "/tmp/out",
        "AEH_CONCURRENCY": "2",
        "AEH_BUDGET_USD": "3.5",
        "AEH_ATTEMPTS": "7",
        "AEH_ALLOW_PAID": "YES",
    }
    config = parse_config(copy.deepcopy(BASE), env=env)
    assert config.output_dir == "/tmp/out" and config.concurrency == 2
    assert config.budget_usd == 3.5 and config.attempts == 7 and config.allow_paid is True


@pytest.mark.parametrize("value", ["0", "false", "no", "off", " nope "])
def test_allow_paid_env_can_switch_spend_off(value: str) -> None:
    config = parse_config(_with(allow_paid=True), env={"AEH_ALLOW_PAID": value})
    assert config.allow_paid is False


def test_empty_env_values_are_ignored() -> None:
    config = parse_config(_with(attempts=3), env={"AEH_ATTEMPTS": "", "AEH_ALLOW_PAID": ""})
    assert config.attempts == 3 and config.allow_paid is False


@pytest.mark.parametrize(
    ("var", "value"),
    [("AEH_CONCURRENCY", "two"), ("AEH_ATTEMPTS", "1.5"), ("AEH_BUDGET_USD", "lots")],
)
def test_bad_env_values(var: str, value: str) -> None:
    with pytest.raises(ConfigError, match=var):
        parse_config(copy.deepcopy(BASE), env={var: value})


def test_env_overrides_are_still_range_checked() -> None:
    with pytest.raises(ConfigError, match="concurrency"):
        parse_config(copy.deepcopy(BASE), env={"AEH_CONCURRENCY": "1000"})
    with pytest.raises(ConfigError, match="budget_usd"):
        parse_config(copy.deepcopy(BASE), env={"AEH_BUDGET_USD": "-2"})


def test_process_environment_is_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AEH_ATTEMPTS", "9")
    assert parse_config(copy.deepcopy(BASE)).attempts == 9


def test_judge_config() -> None:
    config = parse_config(
        _with(judge={"kind": "anthropic", "model": "claude-haiku-5-5", "effort": "medium"}), env={}
    )
    assert config.judge == JudgeConfig("anthropic", "claude-haiku-5-5", "medium")
    assert config.paid


def test_anthropic_agent_is_paid() -> None:
    config = parse_config(
        _agent(
            provider="anthropic",
            model="claude-opus-5-5",
            effort="high",
            max_tokens=2048,
            label="Opus",
        ),
        env={},
    )
    agent = config.agents[0]
    assert agent.model == "claude-opus-5-5" and agent.max_tokens == 2048
    assert agent.label == "Opus" and config.paid
