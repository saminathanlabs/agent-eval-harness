"""Runner: planning, seeds, grading, spend control, determinism and the manifest."""

from __future__ import annotations

import json
import threading
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from agent_eval_harness import SCHEMA_VERSION, __version__
from agent_eval_harness import runner as runner_mod
from agent_eval_harness.config import AgentConfig, ConfigError, load_config, parse_config
from agent_eval_harness.judge import LLMJudge
from agent_eval_harness.providers.anthropic import AnthropicProvider
from agent_eval_harness.providers.fixture import PRESETS, FixtureProvider
from agent_eval_harness.runner import (
    BudgetError,
    Job,
    SpendLedger,
    attempt_seed,
    check_spend_allowed,
    grade_trace,
    load_jsonl,
    load_results,
    make_provider,
    plan_jobs,
    run,
    run_job,
    worst_case_cost,
)
from agent_eval_harness.suites import load_suite
from agent_eval_harness.types import (
    OUTCOME_EXCLUDED,
    OUTCOME_FAIL,
    OUTCOME_PASS,
    STATUS_COMPLETED,
    CheckResult,
    Task,
    Trace,
)

REPO = Path(__file__).resolve().parents[1]
CONFIGS = REPO / "configs"


def _config(tmp: Path, agents: list[dict[str, Any]], **extra: Any) -> Any:
    data = {
        "schema_version": 1,
        "name": "t",
        "agents": agents,
        "attempts": 1,
        "output_dir": str(tmp),
        **extra,
    }
    return parse_config(data, env={})


def _task(task_id: str) -> Task:
    suite = "bfcl" if task_id.startswith("bfcl") else "ops"
    return next(t for t in load_suite(suite).tasks if t.id == task_id)


def _trace(task: Task, status: str, **kw: Any) -> Trace:
    base: dict[str, Any] = {
        "suite": task.suite,
        "task_id": task.id,
        "config": "a",
        "attempt": 1,
        "seed": 1,
        "agent_kind": "simulated",
        "status": status,
    }
    base.update(kw)
    return Trace(**base)


# Fake SDK client ---------------------------------------------------------------------------


class FakeMessages:
    def __init__(self, text: str, input_tokens: int, output_tokens: int) -> None:
        self.text, self.input_tokens, self.output_tokens = text, input_tokens, output_tokens
        self.calls: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    def create(self, **kwargs: Any) -> Any:
        with self._lock:
            self.calls.append(kwargs)
        usage = SimpleNamespace(
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
            cache_read_input_tokens=0,
            cache_creation_input_tokens=0,
        )
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=self.text)],
            stop_reason="end_turn",
            usage=usage,
        )


class FakeClient:
    def __init__(
        self, text: str = "done", input_tokens: int = 100, output_tokens: int = 10
    ) -> None:
        self.messages = FakeMessages(text, input_tokens, output_tokens)


# Oracle and presets ------------------------------------------------------------------------


def test_oracle_passes_every_task_on_every_attempt(tmp_path: Path) -> None:
    config = _config(
        tmp_path,
        [{"name": "oracle", "provider": "oracle"}],
        attempts=3,
        fault_rate=0.3,
        concurrency=8,
    )
    manifest = run(config)
    results = load_results(tmp_path / "results.jsonl")
    assert manifest["jobs"] == len(results) == 76 * 3
    assert {r.task_id for r in results} == {
        t.id for s in ("ops", "bfcl") for t in load_suite(s).tasks
    }
    failing = [(r.task_id, r.attempt, r.code, r.reason) for r in results if not r.passed]
    assert failing == []
    assert all(r.status == STATUS_COMPLETED and r.failure_type is None for r in results)
    # Faults were injected and retried, so the oracle had to work for it.
    traces = load_jsonl(tmp_path / "traces.jsonl")
    assert any(e.get("error_kind") == "transient" for t in traces for e in t["events"])


@pytest.mark.parametrize("profile", sorted(p for p in PRESETS if p != "oracle"))
def test_each_fixture_preset_runs(tmp_path: Path, profile: str) -> None:
    config = _config(
        tmp_path, [{"name": "agent", "provider": "fixture", "profile": profile}], attempts=2
    )
    manifest = run(config)
    results = load_results(tmp_path / "results.jsonl")
    assert len(results) == 76 * 2
    assert {r.agent_kind for r in results} == {"simulated"}
    assert {r.cost_basis for r in results} == {"projected"}
    assert {r.latency_basis for r in results} == {"simulated"}
    assert all(r.cost_usd > 0 and r.latency_ms > 0 for r in results)
    outcomes = Counter(r.outcome for r in results)
    assert outcomes[OUTCOME_PASS] > 0 and outcomes[OUTCOME_FAIL] > 0
    assert outcomes[OUTCOME_EXCLUDED] == 0
    planted = manifest["planted_rates"]["agent"]
    assert set(planted) == {"ops", "bfcl"}
    assert len(planted["ops"]) == 36 and len(planted["bfcl"]) == 40
    assert all(0.0 <= v <= 1.0 for s in planted.values() for v in s.values())


def test_unknown_fixture_profile_is_a_config_error() -> None:
    config = parse_config(
        {
            "schema_version": 1,
            "name": "t",
            "agents": [{"name": "a", "provider": "fixture", "profile": "fixture-nope"}],
        },
        env={},
    )
    with pytest.raises(ConfigError, match="unknown fixture profile"):
        make_provider(config.agents[0], config)


def test_make_provider_builds_the_right_kind() -> None:
    config = parse_config(
        {
            "schema_version": 1,
            "name": "t",
            "fault_rate": 0.2,
            "agents": [
                {"name": "o", "provider": "oracle"},
                {"name": "f", "provider": "fixture", "profile": "fixture-brittle"},
            ],
        },
        env={},
    )
    oracle, fixture = (make_provider(a, config) for a in config.agents)
    assert isinstance(oracle, FixtureProvider) and oracle.profile.name == "oracle"
    assert isinstance(fixture, FixtureProvider) and fixture.profile.name == "fixture-brittle"
    assert fixture.fault_rate == 0.2


# Determinism and seeds ---------------------------------------------------------------------


def test_concurrency_does_not_change_results(tmp_path: Path) -> None:
    env1 = {"AEH_OUTPUT_DIR": str(tmp_path / "c1"), "AEH_CONCURRENCY": "1", "AEH_ATTEMPTS": "2"}
    env8 = {"AEH_OUTPUT_DIR": str(tmp_path / "c8"), "AEH_CONCURRENCY": "8", "AEH_ATTEMPTS": "2"}
    one = load_config(CONFIGS / "fixtures.yaml", env1)
    eight = load_config(CONFIGS / "fixtures.yaml", env8)
    assert one.concurrency == 1 and eight.concurrency == 8
    m1, m8 = run(one), run(eight)
    for name in ("results.jsonl", "traces.jsonl"):
        assert (tmp_path / "c1" / name).read_bytes() == (tmp_path / "c8" / name).read_bytes()
    assert m1["config_hash"] == m8["config_hash"]
    assert m1["planted_rates"] == m8["planted_rates"]
    assert not (tmp_path / "c1" / "traces.partial.jsonl").exists()


def test_results_are_sorted_by_key(tmp_path: Path) -> None:
    config = _config(
        tmp_path,
        [
            {"name": "b", "provider": "oracle"},
            {"name": "a", "provider": "fixture", "profile": "fixture-brittle"},
        ],
        attempts=2,
    )
    run(config)
    rows = load_jsonl(tmp_path / "results.jsonl")
    keys = [(r["suite"], r["task_id"], r["config"], r["attempt"]) for r in rows]
    assert keys == sorted(keys)


def test_attempt_seed_depends_on_suite_task_and_attempt_only() -> None:
    base = attempt_seed(7, "ops", "ops-cat-001", 1)
    assert base == attempt_seed(7, "ops", "ops-cat-001", 1)
    assert 0 <= base < 2**63
    assert base != attempt_seed(8, "ops", "ops-cat-001", 1)
    assert base != attempt_seed(7, "bfcl", "ops-cat-001", 1)
    assert base != attempt_seed(7, "ops", "ops-cat-002", 1)
    assert base != attempt_seed(7, "ops", "ops-cat-001", 2)


def test_every_agent_gets_the_same_seed_for_a_job() -> None:
    config = parse_config(
        {
            "schema_version": 1,
            "name": "t",
            "attempts": 3,
            "agents": [
                {"name": "first", "provider": "oracle"},
                {"name": "second", "provider": "fixture", "profile": "fixture-gullible"},
            ],
        },
        env={},
    )
    suites = {s: load_suite(s) for s in config.suites}
    jobs = plan_jobs(config, suites)
    assert len(jobs) == 76 * 3 * 2
    by_key: dict[tuple[str, str, int], set[int]] = {}
    for job in jobs:
        by_key.setdefault((job.suite, job.task.id, job.attempt), set()).add(job.seed)
        assert job.seed == attempt_seed(config.seed, job.suite, job.task.id, job.attempt)
        assert job.key == (job.suite, job.task.id, job.agent.name, job.attempt)
    assert all(len(seeds) == 1 for seeds in by_key.values())
    assert len({next(iter(s)) for s in by_key.values()}) == len(by_key)


def test_traces_share_seeds_across_agents(tmp_path: Path) -> None:
    config = _config(
        tmp_path,
        [
            {"name": "x", "provider": "oracle"},
            {"name": "y", "provider": "fixture", "profile": "fixture-reliable"},
        ],
        suites=["ops"],
    )
    run(config)
    seeds: dict[tuple[str, int], set[int]] = {}
    for t in load_jsonl(tmp_path / "traces.jsonl"):
        seeds.setdefault((t["task_id"], t["attempt"]), set()).add(t["seed"])
    assert all(len(s) == 1 for s in seeds.values())


# Grading -----------------------------------------------------------------------------------


def test_grade_completed_pass_and_fail() -> None:
    task = _task("ops-cat-001")
    call = {
        "type": "tool_call",
        "step": 1,
        "id": "c1",
        "name": "get_product",
        "arguments": {"sku": "AP-1003"},
    }
    good = grade_trace(
        task, _trace(task, STATUS_COMPLETED, final_answer="It is 129.99 USD.", events=[call])
    )
    assert good.outcome == OUTCOME_PASS and good.grader == "checker" and good.code == "ok"
    assert good.failure_type is None and good.category == "catalog"
    bad = grade_trace(
        task, _trace(task, STATUS_COMPLETED, final_answer="It is 99 USD.", events=[call])
    )
    assert bad.outcome == OUTCOME_FAIL and bad.code == "wrong_value"
    assert bad.failure_type == "wrong_final_answer"


@pytest.mark.parametrize(
    ("status", "failure"),
    [("max_steps", "ran_out_of_steps"), ("timeout", "timeout"), ("refusal", "refused")],
)
def test_grade_failing_statuses(status: str, failure: str) -> None:
    task = _task("ops-cat-001")
    result = grade_trace(task, _trace(task, status, final_answer="129.99"))
    assert result.outcome == OUTCOME_FAIL
    assert result.grader == "status" and result.code == status
    assert result.failure_type == failure


@pytest.mark.parametrize("status", ["provider_error", "harness_error"])
def test_grade_excluded_statuses(status: str) -> None:
    task = _task("ops-cat-001")
    result = grade_trace(task, _trace(task, status, error="boom " * 100))
    assert result.outcome == OUTCOME_EXCLUDED
    assert result.failure_type is None and result.failure_evidence is None
    assert result.code == status and result.reason.startswith("boom")
    assert len(result.reason) <= 300
    plain = grade_trace(task, _trace(task, status))
    assert plain.reason == status


def test_grade_bfcl_uses_tool_calls() -> None:
    task = load_suite("bfcl").tasks[0]
    step = task.solution["steps"][0]
    call = {
        "type": "tool_call",
        "step": 1,
        "id": "c",
        "name": step["tool"],
        "arguments": step["args"],
    }
    result = grade_trace(task, _trace(task, STATUS_COMPLETED, final_answer="Done.", events=[call]))
    assert result.outcome == OUTCOME_PASS


def test_grade_rubric_with_a_judge() -> None:
    task = _task("ops-rub-002")

    class Judge:
        def __init__(self) -> None:
            self.seen: list[Any] = []

        def grade(self, prompt: str, criteria: list[Any], answer: str | None) -> CheckResult:
            self.seen.append((prompt, criteria, answer))
            return CheckResult(False, "rubric_miss", "judge said no", grader="llm_judge")

    judge = Judge()
    answer = "Returns within 30 days, 12 percent fee."
    trace = _trace(
        task,
        STATUS_COMPLETED,
        final_answer=answer,
        events=[{"type": "tool_call", "id": "c", "name": "browse", "arguments": {"path": "/"}}],
    )
    judged = grade_trace(task, trace, judge)  # type: ignore[arg-type]
    assert judged.outcome == OUTCOME_FAIL and judged.grader == "llm_judge"
    assert judge.seen == [(task.prompt, task.check["criteria"], answer)]
    offline = grade_trace(task, trace)
    assert offline.outcome == OUTCOME_PASS and offline.grader == "rubric"
    other = _task("ops-cat-001")
    numbers = grade_trace(other, _trace(other, STATUS_COMPLETED, final_answer="129.99"), judge)  # type: ignore[arg-type]
    assert numbers.grader == "checker" and len(judge.seen) == 1


# Spend control -----------------------------------------------------------------------------


def test_spend_ledger_reserve_and_settle() -> None:
    ledger = SpendLedger(1.0)
    assert ledger.reserve(0.6)
    assert not ledger.reserve(0.5)  # 0.6 reserved + 0.5 > 1.0
    assert ledger.reserved == pytest.approx(0.6)
    ledger.settle(0.6, 0.1)
    assert ledger.reserved == pytest.approx(0.0) and ledger.spent == pytest.approx(0.1)
    assert ledger.reserve(0.9)  # exactly fills the budget
    assert not ledger.reserve(0.001)
    ledger.settle(0.9, 0.9)
    assert ledger.spent == pytest.approx(1.0)
    assert not ledger.reserve(1e-6)
    assert ledger.reserve(0.0)


def test_spend_ledger_never_overcommits_under_threads() -> None:
    ledger = SpendLedger(10.0)
    granted: list[bool] = []
    lock = threading.Lock()

    def worker() -> None:
        for _ in range(50):
            ok = ledger.reserve(0.1)
            with lock:
                granted.append(ok)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(granted) == 100
    assert ledger.reserved == pytest.approx(10.0)


def _anthropic_agent(model: str = "claude-opus-5-5") -> AgentConfig:
    return AgentConfig(
        name="live", provider="anthropic", model=model, effort="medium", max_tokens=4096
    )


def test_worst_case_cost() -> None:
    config = load_config(CONFIGS / "live-anthropic.yaml", env={})
    fixtures = load_config(CONFIGS / "fixtures.yaml", env={})
    task = _task("ops-cat-001")
    for agent in fixtures.agents:
        assert worst_case_cost(agent, task, fixtures) == 0.0
    assert worst_case_cost(AgentConfig(name="o", provider="oracle"), task, fixtures) == 0.0
    opus = worst_case_cost(_anthropic_agent(), task, config)
    per_call = (20000 * 4.0 + 4096 * 20.0) / 1_000_000
    assert opus == pytest.approx(task.max_steps * per_call)
    # Haiku reserves at its long-context (most expensive) tier.
    haiku = worst_case_cost(_anthropic_agent("claude-haiku-5-5"), task, config)
    assert haiku == pytest.approx(task.max_steps * (20000 * 0.5 + 4096 * 2.5) / 1_000_000)
    for agent in config.agents:
        assert worst_case_cost(agent, task, config) > 0
    with pytest.raises(BudgetError, match="no price"):
        worst_case_cost(_anthropic_agent("claude-unknown"), task, config)


def test_live_config_as_shipped_refuses_to_start(tmp_path: Path) -> None:
    config = load_config(
        CONFIGS / "live-anthropic.yaml", env={"AEH_OUTPUT_DIR": str(tmp_path / "live")}
    )
    assert config.paid and not config.allow_paid and config.budget_usd == 0
    with pytest.raises(BudgetError, match="allow_paid"):
        check_spend_allowed(config, env_has_key=True)
    with pytest.raises(BudgetError, match="allow_paid"):
        run(config, env_has_key=True)
    assert not (tmp_path / "live").exists()


def test_paid_run_needs_budget_and_key() -> None:
    allowed = load_config(
        CONFIGS / "live-anthropic.yaml", env={"AEH_ALLOW_PAID": "1", "AEH_BUDGET_USD": "5"}
    )
    assert allowed.allow_paid and allowed.budget_usd == 5.0
    with pytest.raises(BudgetError, match="ANTHROPIC_API_KEY"):
        check_spend_allowed(allowed, env_has_key=False)
    check_spend_allowed(allowed, env_has_key=True)
    no_budget = load_config(CONFIGS / "live-anthropic.yaml", env={"AEH_ALLOW_PAID": "true"})
    with pytest.raises(BudgetError):
        check_spend_allowed(no_budget, env_has_key=True)
    fixtures = load_config(CONFIGS / "fixtures.yaml", env={})
    check_spend_allowed(fixtures, env_has_key=False)


def test_paid_job_is_refused_without_ledger_or_budget() -> None:
    config = load_config(CONFIGS / "live-anthropic.yaml", env={})
    task = _task("ops-cat-001")
    job = Job(config.agents[0], "ops", task, 1, attempt_seed(1, "ops", task.id, 1))
    for ledger in (None, SpendLedger(0.01)):
        trace = run_job(job, config, ledger)
        assert trace.status == "harness_error" and trace.agent_kind == "live"
        assert trace.error is not None and "budget exhausted" in trace.error


def test_paid_job_reserves_then_settles_actual_cost(monkeypatch: pytest.MonkeyPatch) -> None:
    config = load_config(CONFIGS / "live-anthropic.yaml", env={})
    client = FakeClient(text="It costs 129.99 USD.", input_tokens=1000, output_tokens=100)
    monkeypatch.setattr(
        runner_mod,
        "make_provider",
        lambda agent, cfg: AnthropicProvider(
            str(agent.model), str(agent.effort), agent.max_tokens, client=client
        ),
    )
    task = _task("ops-cat-001")
    job = Job(config.agents[0], "ops", task, 1, 42)
    ledger = SpendLedger(10.0)
    trace = run_job(job, config, ledger)
    assert trace.status == STATUS_COMPLETED and trace.agent_kind == "live"
    assert trace.cost_basis == "billed" and trace.latency_basis == "measured"
    assert trace.cost_usd == pytest.approx((1000 * 4.0 + 100 * 20.0) / 1_000_000)
    assert ledger.reserved == pytest.approx(0.0)
    assert ledger.spent == pytest.approx(trace.cost_usd)
    assert grade_trace(task, trace).outcome == OUTCOME_PASS


def test_broken_job_becomes_harness_error(monkeypatch: pytest.MonkeyPatch) -> None:
    config = load_config(CONFIGS / "live-anthropic.yaml", env={})

    def explode(agent: AgentConfig, cfg: Any) -> Any:
        raise RuntimeError("no client")

    monkeypatch.setattr(runner_mod, "make_provider", explode)
    ledger = SpendLedger(10.0)
    task = _task("ops-cat-001")
    trace = run_job(Job(config.agents[0], "ops", task, 1, 1), config, ledger)
    assert trace.status == "harness_error" and trace.agent_kind == "live"
    assert trace.error == "RuntimeError: no client"
    assert ledger.reserved == pytest.approx(0.0) and ledger.spent == 0.0
    fixtures = load_config(CONFIGS / "fixtures.yaml", env={})
    simulated = run_job(Job(fixtures.agents[0], "ops", task, 1, 1), fixtures)
    assert simulated.status == "harness_error" and simulated.agent_kind == "simulated"


def test_paid_run_stops_scheduling_when_budget_is_spent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = {
        "schema_version": 1,
        "name": "paid",
        "suites": ["ops"],
        "attempts": 1,
        "concurrency": 1,
        "budget_usd": 2.0,
        "allow_paid": True,
        "output_dir": str(tmp_path),
        "agents": [
            {"name": "opus", "provider": "anthropic", "model": "claude-opus-5-5", "effort": "low"}
        ],
    }
    config = parse_config(data, env={})
    # 100k in + 10k out on Opus is 0.60 USD per call; every task answers in one call.
    client = FakeClient(text="It costs 129.99 USD.", input_tokens=100_000, output_tokens=10_000)
    monkeypatch.setattr(
        runner_mod,
        "make_provider",
        lambda agent, cfg: AnthropicProvider(
            str(agent.model), str(agent.effort), agent.max_tokens, client=client
        ),
    )
    manifest = run(config, env_has_key=True)
    results = load_results(tmp_path / "results.jsonl")
    ran = [r for r in results if r.status == STATUS_COMPLETED]
    refused = [r for r in results if r.status == "harness_error"]
    assert len(ran) == 2 and len(refused) == 34
    assert all(r.outcome == OUTCOME_EXCLUDED for r in refused)
    assert manifest["spend_usd"] == pytest.approx(1.2)
    assert manifest["spend_usd"] <= config.budget_usd
    assert len(client.messages.calls) == 2
    assert manifest["agents"]["opus"]["agent_kind"] == "live"


def test_judge_spend_is_recorded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data = {
        "schema_version": 1,
        "name": "judged",
        "suites": ["ops"],
        "attempts": 1,
        "budget_usd": 1.0,
        "allow_paid": True,
        "output_dir": str(tmp_path),
        "agents": [{"name": "o", "provider": "oracle"}],
        "judge": {"kind": "anthropic", "model": "claude-haiku-5-5"},
    }
    config = parse_config(data, env={})
    verdict = json.dumps({"criteria": {}, "reason": "x"})
    client = FakeClient(text=verdict, input_tokens=1000, output_tokens=100)
    monkeypatch.setattr(
        runner_mod, "LLMJudge", lambda model, effort: LLMJudge(model, effort, client=client)
    )
    with pytest.raises(BudgetError):
        run(config, env_has_key=False)
    manifest = run(config, env_has_key=True)
    # Two rubric tasks, one attempt each: two judge calls on Haiku.
    assert len(client.messages.calls) == 2
    assert manifest["judge_spend_usd"] == pytest.approx(2 * (1000 * 0.10 + 100 * 0.50) / 1e6)
    assert manifest["spend_usd"] == 0.0
    graders = {r.task_id: r.grader for r in load_results(tmp_path / "results.jsonl")}
    assert graders["ops-rub-001"] == "llm_judge" and graders["ops-cat-001"] == "checker"


# Manifest ----------------------------------------------------------------------------------


def test_manifest_fields(tmp_path: Path) -> None:
    config = _config(
        tmp_path,
        [
            {"name": "o", "provider": "oracle", "label": "Oracle"},
            {"name": "f", "provider": "fixture", "profile": "fixture-reliable"},
        ],
        attempts=2,
    )
    calls: list[tuple[int, int]] = []
    manifest = run(config, progress=lambda done, total: calls.append((done, total)))
    on_disk = json.loads((tmp_path / "manifest.json").read_text("utf-8"))
    assert on_disk == json.loads(json.dumps(manifest))
    assert manifest["schema_version"] == SCHEMA_VERSION
    assert manifest["package_version"] == __version__
    assert manifest["run_name"] == "t"
    assert manifest["config_hash"] == config.result_hash()
    assert len(manifest["config_hash"]) == 64
    assert manifest["config"] == config.to_dict()
    for name in ("ops", "bfcl"):
        suite = load_suite(name)
        assert manifest["suites"][name] == {"sha256": suite.sha256, "tasks": len(suite.tasks)}
    assert manifest["jobs"] == 76 * 2 * 2
    assert manifest["spend_usd"] == 0.0 and manifest["judge_spend_usd"] == 0.0
    assert manifest["agent_order"] == ["o", "f"]
    assert manifest["agents"]["o"] == {
        "provider": "oracle",
        "profile": None,
        "model": None,
        "label": "Oracle",
        "agent_kind": "simulated",
    }
    assert set(manifest["planted_rates"]) == {"o", "f"}
    assert all(v == 1.0 for s in manifest["planted_rates"]["o"].values() for v in s.values())
    for key in ("python", "started_at", "finished_at", "wall_seconds", "git_commit"):
        assert key in manifest
    assert calls[-1] == (manifest["jobs"], manifest["jobs"]) and len(calls) == manifest["jobs"]
    assert sorted(p.name for p in tmp_path.iterdir()) == [
        "manifest.json",
        "results.jsonl",
        "traces.jsonl",
    ]


def test_traces_on_disk_are_redacted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "sk-" + "ant-" + "a" * 30
    config = _config(tmp_path, [{"name": "o", "provider": "oracle"}], suites=["bfcl"])
    real = runner_mod.run_job

    def leaky(job: Job, cfg: Any, ledger: Any = None) -> Trace:
        trace = real(job, cfg, ledger)
        trace.error = f"header x-api-key: {secret}"
        return trace

    monkeypatch.setattr(runner_mod, "run_job", leaky)
    run(config)
    text = (tmp_path / "traces.jsonl").read_text("utf-8")
    assert secret not in text and "[REDACTED]" in text


def test_git_commit_lookup(tmp_path: Path) -> None:
    git = tmp_path / ".git"
    git.mkdir()
    nested = tmp_path / "a" / "b"
    nested.mkdir(parents=True)
    (git / "HEAD").write_text("abc123\n", "utf-8")
    assert runner_mod._git_commit(nested) == "abc123"
    (git / "HEAD").write_text("ref: refs/heads/main\n", "utf-8")
    assert runner_mod._git_commit(tmp_path) is None
    (git / "packed-refs").write_text("# pack\ndef456 refs/heads/main\n", "utf-8")
    assert runner_mod._git_commit(tmp_path) == "def456"
    (git / "refs" / "heads").mkdir(parents=True)
    (git / "refs" / "heads" / "main").write_text("fff000\n", "utf-8")
    assert runner_mod._git_commit(tmp_path) == "fff000"
    (git / "packed-refs").unlink()
    (git / "refs" / "heads" / "main").unlink()
    assert runner_mod._git_commit(tmp_path) is None


def test_load_jsonl_skips_blank_lines(tmp_path: Path) -> None:
    path = tmp_path / "x.jsonl"
    path.write_text('{"a": 1}\n\n  \n{"a": 2}\n', "utf-8")
    assert load_jsonl(path) == [{"a": 1}, {"a": 2}]
