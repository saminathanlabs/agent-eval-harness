"""Simulations that check the statistics instead of assuming them.

1. ``coverage_grid``: how often the 95% interval contains the true rate, for
   few and many tasks and for rates near 0, 0.5 and 1, next to a naive Wilson
   interval that treats every attempt as independent.
2. ``interval_runs``: 100 simulated evaluation runs of one fixture (planted mean
   0.70), used by the dashboard's hero scene.
3. ``gate_power``: how often the paired gate blocks for a given true drop, with
   common random numbers (the harness's own seeds) and with independent seeds
   (closer to a live API, where only harness noise is shared).
4. ``harness_coverage``: end-to-end runs of the real loop, toolbox and checkers
   with fresh planted task rates each time.

Task difficulty is drawn from a beta distribution with a given mean and
concentration, the same model the fixture provider uses. All draws are seeded.
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence
from dataclasses import replace

from agent_eval_harness.stats import (
    TaskCount,
    estimate,
    minimum_detectable_effect,
    paired_difference,
    wilson,
)
from agent_eval_harness.types import JSON

Z95 = 1.959963984540054


def _task_rates(rng: random.Random, n: int, mean: float, concentration: float) -> list[float]:
    if mean <= 0.0 or mean >= 1.0:
        return [mean] * n
    a, b = mean * concentration, (1 - mean) * concentration
    return [rng.betavariate(a, b) for _ in range(n)]


def _counts(rng: random.Random, rates: Sequence[float], k: int) -> list[TaskCount]:
    return [
        TaskCount(str(i), sum(rng.random() < p for _ in range(k)), k) for i, p in enumerate(rates)
    ]


def coverage_grid(
    *,
    tasks: Sequence[int] = (5, 20, 80),
    means: Sequence[float] = (0.02, 0.5, 0.98),
    attempts: int = 5,
    concentration: float = 4.0,
    reps: int = 1000,
    seed: int = 11,
) -> list[JSON]:
    rng = random.Random(seed)  # noqa: S311 - simulation, not security
    rows = []
    for n in tasks:
        for m in means:
            covered = naive = 0
            width = 0.0
            for _ in range(reps):
                counts = _counts(rng, _task_rates(rng, n, m, concentration), attempts)
                est = estimate(counts)
                covered += est.low <= m <= est.high
                width += est.high - est.low
                passes = sum(c.passes for c in counts)
                lo, hi = wilson(passes / (n * attempts), n * attempts, Z95)
                naive += lo <= m <= hi
            rows.append(
                {
                    "tasks": n,
                    "true_rate": m,
                    "attempts": attempts,
                    "reps": reps,
                    "coverage": covered / reps,
                    "naive_wilson_coverage": naive / reps,
                    "mean_width": width / reps,
                }
            )
    return rows


def interval_runs(
    *,
    runs: int = 100,
    tasks: int = 76,
    attempts: int = 5,
    mean: float = 0.70,
    concentration: float = 4.0,
    seed: int = 7,
) -> JSON:
    rng = random.Random(seed)  # noqa: S311 - simulation, not security
    out = []
    for i in range(runs):
        est = estimate(_counts(rng, _task_rates(rng, tasks, mean, concentration), attempts))
        out.append(
            {
                "run": i + 1,
                "rate": est.rate,
                "low": est.low,
                "high": est.high,
                "covered": est.low <= mean <= est.high,
            }
        )
    return {
        "truth": mean,
        "tasks": tasks,
        "attempts": attempts,
        "runs": out,
        "coverage": sum(r["covered"] for r in out) / runs,
    }


def gate_power(
    *,
    deltas: Sequence[float] = (0.0, 0.02, 0.05, 0.08, 0.10, 0.15),
    tasks: int = 40,
    attempts: int = 5,
    mean: float = 0.80,
    concentration: float = 4.0,
    tolerance: float = 0.02,
    reps: int = 1000,
    seed: int = 5,
) -> JSON:
    rng = random.Random(seed)  # noqa: S311 - simulation, not security
    curves: JSON = {}
    for crn in (True, False):
        rows = []
        for delta in deltas:
            blocks = 0
            mdes = []
            for _ in range(reps):
                rates = _task_rates(rng, tasks, mean, concentration)
                base, cand = [], []
                for i, p in enumerate(rates):
                    q = max(0.0, p - delta)
                    ub = [rng.random() for _ in range(attempts)]
                    uc = ub if crn else [rng.random() for _ in range(attempts)]
                    base.append(TaskCount(str(i), sum(u < p for u in ub), attempts))
                    cand.append(TaskCount(str(i), sum(u < q for u in uc), attempts))
                diff = paired_difference(cand, base)
                se = 0.0 if math.isnan(diff.se) else diff.se
                blocks += diff.mean + diff.critical * se < -tolerance
                mdes.append(minimum_detectable_effect(se, tasks, tolerance))
            rows.append(
                {"delta": delta, "block_rate": blocks / reps, "mean_mde": sum(mdes) / len(mdes)}
            )
        curves["common_random_numbers" if crn else "independent_seeds"] = rows
    return {
        "tasks": tasks,
        "attempts": attempts,
        "mean": mean,
        "tolerance": tolerance,
        "reps": reps,
        "curves": curves,
    }


def harness_coverage(
    runs: int = 30, attempts: int = 5, profile: str = "fixture-reliable", seed: int = 3
) -> JSON:
    """End-to-end: fresh planted rates and seeds each run, through the real loop."""
    from agent_eval_harness.agent import EpisodeLimits, run_episode  # noqa: PLC0415
    from agent_eval_harness.config import AgentConfig, RunConfig  # noqa: PLC0415
    from agent_eval_harness.providers import fixture  # noqa: PLC0415
    from agent_eval_harness.providers.base import EpisodeContext  # noqa: PLC0415
    from agent_eval_harness.runner import attempt_seed, grade_trace  # noqa: PLC0415
    from agent_eval_harness.suites import load_suite  # noqa: PLC0415
    from agent_eval_harness.toolbox import Toolbox  # noqa: PLC0415

    base_profile = fixture.PRESETS[profile]
    suites = [load_suite("ops"), load_suite("bfcl")]
    config = RunConfig(name="harness-coverage", agents=(AgentConfig("a", "fixture", profile),))
    rows = []
    for run in range(runs):
        prof = replace(base_profile, planting_seed=f"coverage-{seed}-{run}")
        truth_rates: list[float] = []
        results = []
        for suite in suites:
            for task in suite.tasks:
                truth_rates.append(prof.planted_rate(task))
                for attempt in range(1, attempts + 1):
                    s = attempt_seed(seed * 1000 + run, suite.name, task.id, attempt)
                    provider = fixture.FixtureProvider(prof, fault_rate=config.fault_rate)
                    toolbox = Toolbox(
                        tools={t.name: t for t in task.tools},
                        seed=s,
                        fault_rate=config.fault_rate if suite.name == "ops" else 0,
                        executor="bfcl" if suite.name == "bfcl" else "ops",
                    )
                    trace = run_episode(
                        task,
                        provider,
                        toolbox,
                        EpisodeContext(task, "a", attempt, s),
                        EpisodeLimits(task.max_steps, 120.0),
                    )
                    results.append(grade_trace(task, trace))
        passes: dict[str, int] = {}
        for r in results:
            key = f"{r.suite}/{r.task_id}"
            passes[key] = passes.get(key, 0) + r.passed
        est = estimate([TaskCount(k, v, attempts) for k, v in sorted(passes.items())])
        # Truth here is the mean planted rate of the tasks drawn in this run (the tasks
        # held fixed). The interval also allows for which tasks were drawn, so coverage
        # of this target is expected to sit above 95%.
        truth = sum(truth_rates) / len(truth_rates)
        rows.append(
            {
                "run": run + 1,
                "rate": est.rate,
                "low": est.low,
                "high": est.high,
                "task_mean_truth": truth,
                "covered_task_mean": est.low <= truth <= est.high,
            }
        )
    return {
        "profile": profile,
        "runs": rows,
        "tasks": len(truth_rates),
        "attempts": attempts,
        "coverage_of_task_mean": sum(r["covered_task_mean"] for r in rows) / runs,
        "note": "Truth is the mean planted rate of the tasks in each run.",
    }


def run_all(reps: int = 1000, harness_runs: int = 30) -> JSON:
    return {
        "coverage_grid": coverage_grid(reps=reps),
        "interval_runs": interval_runs(),
        "gate_power": gate_power(reps=reps),
        "harness_coverage": harness_coverage(runs=harness_runs),
    }
