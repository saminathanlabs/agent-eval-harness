"""Run planning and execution.

Jobs are ``agent × suite × task × attempt``. The seed of an attempt depends on
the base seed, suite, task and attempt number only, so every agent sees the
same tool faults (common random numbers) and paired comparisons are sharper.

Execution uses a thread pool (model calls are I/O bound). Only the main thread
writes files; every trace is redacted before it is written. Output files are
sorted by key at the end, so concurrency 1 and 8 give identical files.

Spend is default-deny: a configuration with a paid provider refuses to start
unless ``allow_paid`` is set and the budget is positive, and every paid attempt
reserves its worst-case cost in a shared ledger before it runs.
"""

from __future__ import annotations

import hashlib
import json
import platform
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agent_eval_harness import SCHEMA_VERSION, __version__
from agent_eval_harness.agent import EpisodeLimits, run_episode
from agent_eval_harness.checkers import grade
from agent_eval_harness.config import AgentConfig, ConfigError, RunConfig
from agent_eval_harness.judge import LLMJudge
from agent_eval_harness.pricing import PricingError, load_prices
from agent_eval_harness.providers.base import EpisodeContext, Provider
from agent_eval_harness.providers.fixture import PRESETS, FixtureProvider
from agent_eval_harness.redact import redact
from agent_eval_harness.suites import Suite, load_suite
from agent_eval_harness.taxonomy import classify
from agent_eval_harness.toolbox import Toolbox
from agent_eval_harness.types import (
    JSON,
    OUTCOME_EXCLUDED,
    OUTCOME_FAIL,
    OUTCOME_PASS,
    STATUS_HARNESS_ERROR,
    Result,
    Task,
    Trace,
    outcome_for_status,
)


class BudgetError(RuntimeError):
    """A paid run was not allowed or ran out of budget."""


@dataclass(frozen=True)
class Job:
    agent: AgentConfig
    suite: str
    task: Task
    attempt: int
    seed: int

    @property
    def key(self) -> tuple[str, str, str, int]:
        return (self.suite, self.task.id, self.agent.name, self.attempt)


def attempt_seed(base: int, suite: str, task_id: str, attempt: int) -> int:
    digest = hashlib.sha256(f"{base}|{suite}|{task_id}|{attempt}".encode()).digest()
    return int.from_bytes(digest[:8], "big") >> 1


class SpendLedger:
    """Thread-safe budget: reserve worst case before a call, settle after."""

    def __init__(self, budget_usd: float) -> None:
        self.budget = budget_usd
        self.reserved = 0.0
        self.spent = 0.0
        self._lock = threading.Lock()

    def reserve(self, amount: float) -> bool:
        with self._lock:
            if self.spent + self.reserved + amount > self.budget + 1e-12:
                return False
            self.reserved += amount
            return True

    def settle(self, reserved: float, actual: float) -> None:
        with self._lock:
            self.reserved -= reserved
            self.spent += actual


def make_provider(agent: AgentConfig, config: RunConfig) -> Provider:
    """A fresh provider for one job (providers keep per-episode state)."""
    if agent.provider in {"fixture", "oracle"}:
        name = "oracle" if agent.provider == "oracle" else str(agent.profile)
        if name not in PRESETS:
            raise ConfigError(f"unknown fixture profile {name!r}; known {sorted(PRESETS)}")
        return FixtureProvider(PRESETS[name], fault_rate=config.fault_rate)
    if agent.provider == "anthropic":
        from agent_eval_harness.providers.anthropic import AnthropicProvider  # noqa: PLC0415

        return AnthropicProvider(
            model=str(agent.model), effort=str(agent.effort), max_tokens=agent.max_tokens
        )
    raise ConfigError(f"unknown provider {agent.provider!r}")  # pragma: no cover


def worst_case_cost(agent: AgentConfig, task: Task, config: RunConfig) -> float:
    """Upper bound on one attempt's cost, used to reserve budget."""
    if agent.provider != "anthropic":
        return 0.0
    try:
        rates = load_prices().price(str(agent.model)).rates_for(10**9)
    except PricingError as exc:
        raise BudgetError(f"no price for {agent.model}: {exc}") from None
    per_call = config.max_input_tokens_per_call * rates.input + agent.max_tokens * rates.output
    return task.max_steps * per_call / 1_000_000


def check_spend_allowed(config: RunConfig, env_has_key: bool) -> None:
    if not config.paid:
        return
    if not config.allow_paid or config.budget_usd <= 0:
        raise BudgetError(
            "this configuration calls a paid API; set allow_paid: true and a "
            "positive budget_usd (or AEH_ALLOW_PAID=1 and AEH_BUDGET_USD) to run it"
        )
    if not env_has_key:
        raise BudgetError("ANTHROPIC_API_KEY is not set in the environment")


def plan_jobs(config: RunConfig, suites: dict[str, Suite]) -> list[Job]:
    jobs: list[Job] = []
    for suite_name in config.suites:
        for task in suites[suite_name].tasks:
            for attempt in range(1, config.attempts + 1):
                seed = attempt_seed(config.seed, suite_name, task.id, attempt)
                jobs.extend(Job(agent, suite_name, task, attempt, seed) for agent in config.agents)
    return jobs


def grade_trace(task: Task, trace: Trace, judge: LLMJudge | None = None) -> Result:
    """Turn a trace into a graded result with a failure type.

    With a ``judge``, rubric tasks are graded by the LLM judge (fail closed);
    every other check stays deterministic.
    """
    outcome = outcome_for_status(trace.status)
    check = None
    if outcome is None:
        calls = [{"name": c["name"], "arguments": c["arguments"]} for c in trace.tool_calls()]
        if judge is not None and task.check.get("type") == "rubric":
            check = judge.grade(task.prompt, task.check["criteria"], trace.final_answer)
        else:
            check = grade(task.check, trace.final_answer, trace.changes, calls)
        outcome = OUTCOME_PASS if check.passed else OUTCOME_FAIL
    failure = classify(trace, check, outcome)
    return Result(
        suite=trace.suite,
        task_id=trace.task_id,
        category=task.category,
        config=trace.config,
        attempt=trace.attempt,
        agent_kind=trace.agent_kind,
        status=trace.status,
        outcome=outcome,
        grader=check.grader if check else "status",
        code=check.code if check else trace.status,
        reason=(check.reason if check else (trace.error or trace.status))[:300],
        failure_type=failure.failure_type if failure else None,
        failure_evidence=failure.evidence[:300] if failure else None,
        cost_usd=trace.cost_usd,
        cost_basis=trace.cost_basis,
        latency_ms=trace.latency_ms,
        latency_basis=trace.latency_basis,
        input_tokens=trace.usage.input_tokens,
        output_tokens=trace.usage.output_tokens,
        steps=trace.steps,
    )


def run_job(job: Job, config: RunConfig, ledger: SpendLedger | None = None) -> Trace:
    reserve = worst_case_cost(job.agent, job.task, config)
    if reserve > 0 and (ledger is None or not ledger.reserve(reserve)):
        return Trace(
            suite=job.suite,
            task_id=job.task.id,
            config=job.agent.name,
            attempt=job.attempt,
            seed=job.seed,
            agent_kind="live",
            status=STATUS_HARNESS_ERROR,
            error="budget exhausted; attempt not run",
        )
    try:
        provider = make_provider(job.agent, config)
        toolbox = Toolbox(
            tools={t.name: t for t in job.task.tools},
            seed=job.seed,
            fault_rate=config.fault_rate if job.suite == "ops" else 0.0,
            executor="bfcl" if job.suite == "bfcl" else "ops",
        )
        context = EpisodeContext(
            task=job.task, config=job.agent.name, attempt=job.attempt, seed=job.seed
        )
        trace = run_episode(
            job.task,
            provider,
            toolbox,
            context,
            EpisodeLimits(max_steps=job.task.max_steps, deadline_s=config.deadline_s),
        )
    except Exception as exc:  # noqa: BLE001 - a broken job is recorded and excluded, not fatal
        trace = Trace(
            suite=job.suite,
            task_id=job.task.id,
            config=job.agent.name,
            attempt=job.attempt,
            seed=job.seed,
            agent_kind="simulated" if job.agent.provider != "anthropic" else "live",
            status=STATUS_HARNESS_ERROR,
            error=f"{type(exc).__name__}: {exc}"[:500],
        )
    finally:
        if reserve > 0 and ledger is not None:
            ledger.settle(reserve, 0.0)
    if reserve > 0 and ledger is not None:
        ledger.settle(0.0, trace.cost_usd)
    return trace


def _git_commit(start: Path) -> str | None:
    for folder in (start, *start.parents):
        head = folder / ".git" / "HEAD"
        if head.is_file():
            ref = head.read_text("utf-8").strip()
            if ref.startswith("ref: "):
                ref_file = folder / ".git" / ref[5:]
                if ref_file.is_file():
                    return ref_file.read_text("utf-8").strip()
                packed = folder / ".git" / "packed-refs"
                if packed.is_file():
                    for line in packed.read_text("utf-8").splitlines():
                        if line.endswith(ref[5:]):
                            return line.split()[0]
                return None
            return ref
    return None


def _write_jsonl(path: Path, rows: list[JSON]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n")
    tmp.replace(path)


def planted_rates(config: RunConfig, suites: dict[str, Suite]) -> dict[str, Any]:
    """True per-suite rates of fixture agents (mean of planted per-task rates)."""
    out: dict[str, Any] = {}
    for agent in config.agents:
        if agent.provider not in {"fixture", "oracle"}:
            continue
        profile = PRESETS["oracle" if agent.provider == "oracle" else str(agent.profile)]
        out[agent.name] = {
            s: {t.id: round(profile.planted_rate(t), 6) for t in suites[s].tasks}
            for s in config.suites
        }
    return out


def run(
    config: RunConfig, env_has_key: bool = False, progress: Callable[[int, int], None] | None = None
) -> JSON:
    """Execute a configuration and write traces, results and a manifest."""
    check_spend_allowed(config, env_has_key)
    started = datetime.now(UTC)
    t0 = time.monotonic()
    suites = {name: load_suite(name) for name in config.suites}
    jobs = plan_jobs(config, suites)
    out = Path(config.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    ledger = SpendLedger(config.budget_usd) if config.paid else None
    tasks = {(j.suite, j.task.id): j.task for j in jobs}
    judge = (
        LLMJudge(str(config.judge.model), config.judge.effort)
        if config.judge.kind == "anthropic"
        else None
    )

    traces: list[JSON] = []
    results: list[JSON] = []
    partial = out / "traces.partial.jsonl"
    with (
        partial.open("w", encoding="utf-8") as stream,
        ThreadPoolExecutor(max_workers=config.concurrency) as pool,
    ):
        futures: list[Future[Trace]] = [pool.submit(run_job, j, config, ledger) for j in jobs]
        for done, future in enumerate(futures, start=1):
            trace = future.result()
            record = redact(trace.to_dict())
            stream.write(json.dumps(record, sort_keys=True, ensure_ascii=False) + "\n")
            stream.flush()
            traces.append(record)
            results.append(grade_trace(tasks[(trace.suite, trace.task_id)], trace, judge).to_dict())
            if progress:
                progress(done, len(jobs))

    def key(row: JSON) -> tuple[str, str, str, int]:
        return (row["suite"], row["task_id"], row["config"], row["attempt"])

    _write_jsonl(out / "traces.jsonl", sorted(traces, key=key))
    _write_jsonl(out / "results.jsonl", sorted(results, key=key))
    partial.unlink()
    manifest: JSON = {
        "schema_version": SCHEMA_VERSION,
        "package_version": __version__,
        "run_name": config.name,
        "config": config.to_dict(),
        "config_hash": config.result_hash(),
        "suites": {
            s: {"sha256": suites[s].sha256, "tasks": len(suites[s].tasks)} for s in config.suites
        },
        "agents": {
            a.name: {
                "provider": a.provider,
                "profile": a.profile,
                "model": a.model,
                "label": a.label,
                "agent_kind": "live" if a.provider == "anthropic" else "simulated",
            }
            for a in config.agents
        },
        "agent_order": [a.name for a in config.agents],
        "planted_rates": planted_rates(config, suites),
        "jobs": len(jobs),
        "git_commit": _git_commit(Path.cwd()),
        "python": platform.python_version(),
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "wall_seconds": round(time.monotonic() - t0, 3),
        "spend_usd": round(ledger.spent, 6) if ledger else 0.0,
        "judge_spend_usd": round(judge.cost_usd, 6) if judge else 0.0,
    }
    # Wall time and timestamps differ between runs; everything else is deterministic.
    (out / "manifest.json").write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return manifest


def load_jsonl(path: str | Path) -> list[JSON]:
    rows = []
    with Path(path).open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def load_results(path: str | Path) -> list[Result]:
    return [Result.from_dict(r) for r in load_jsonl(path)]


__all__ = [
    "OUTCOME_EXCLUDED",
    "BudgetError",
    "Job",
    "SpendLedger",
    "attempt_seed",
    "grade_trace",
    "load_jsonl",
    "load_results",
    "make_provider",
    "plan_jobs",
    "run",
    "run_job",
    "worst_case_cost",
]
