"""Per-task counts, cost and latency summaries from graded results."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence

from agent_eval_harness.stats import TaskCount, percentile
from agent_eval_harness.types import JSON, OUTCOME_EXCLUDED, OUTCOME_PASS, Result


def task_counts(
    results: Iterable[Result], config: str, suite: str | None = None, category: str | None = None
) -> list[TaskCount]:
    """Passes and graded attempts per task; excluded attempts are left out."""
    passes: Counter[str] = Counter()
    attempts: Counter[str] = Counter()
    for r in results:
        if (
            r.config != config
            or (suite and r.suite != suite)
            or (category and r.category != category)
            or r.outcome == OUTCOME_EXCLUDED
        ):
            continue
        key = f"{r.suite}/{r.task_id}"
        attempts[key] += 1
        passes[key] += r.outcome == OUTCOME_PASS
    return [TaskCount(k, passes[k], attempts[k]) for k in sorted(attempts)]


def completion_rate(results: Sequence[Result], config: str, suite: str | None = None) -> float:
    rows = [r for r in results if r.config == config and (suite is None or r.suite == suite)]
    if not rows:
        return 0.0
    return sum(r.outcome != OUTCOME_EXCLUDED for r in rows) / len(rows)


def cost_latency(results: Sequence[Result]) -> JSON:
    """Totals and percentiles, with the basis of each number made explicit."""
    rows = [r for r in results if r.outcome != OUTCOME_EXCLUDED]
    if not rows:
        return {"attempts": 0}
    cost = sum(r.cost_usd for r in rows)
    passes = sum(r.outcome == OUTCOME_PASS for r in rows)
    lat = [r.latency_ms for r in rows]
    return {
        "attempts": len(rows),
        "cost_basis": sorted({r.cost_basis for r in rows}),
        "latency_basis": sorted({r.latency_basis for r in rows}),
        "cost_total_usd": round(cost, 6),
        "cost_per_attempt_usd": round(cost / len(rows), 8),
        "cost_per_success_usd": round(cost / passes, 8) if passes else None,
        "latency_p50_ms": round(percentile(lat, 50), 1),
        "latency_p95_ms": round(percentile(lat, 95), 1),
        "latency_mean_ms": round(sum(lat) / len(lat), 1),
        "input_tokens": sum(r.input_tokens for r in rows),
        "output_tokens": sum(r.output_tokens for r in rows),
        "mean_steps": round(sum(r.steps for r in rows) / len(rows), 2),
    }


def per_task_table(results: Sequence[Result]) -> list[JSON]:
    """One row per task and configuration: pass rate, cost and latency."""
    groups: dict[tuple[str, str, str], list[Result]] = defaultdict(list)
    for r in results:
        groups[(r.suite, r.task_id, r.config)].append(r)
    rows = []
    for (suite, task_id, config), rs in sorted(groups.items()):
        graded = [r for r in rs if r.outcome != OUTCOME_EXCLUDED]
        lat = [r.latency_ms for r in graded]
        rows.append(
            {
                "suite": suite,
                "task_id": task_id,
                "category": rs[0].category,
                "config": config,
                "passes": sum(r.outcome == OUTCOME_PASS for r in graded),
                "attempts": len(graded),
                "excluded": len(rs) - len(graded),
                "cost_mean_usd": round(sum(r.cost_usd for r in graded) / len(graded), 8)
                if graded
                else None,
                "latency_p50_ms": round(percentile(lat, 50), 1) if lat else None,
                "latency_p95_ms": round(percentile(lat, 95), 1) if lat else None,
                "failure_types": dict(Counter(r.failure_type for r in rs if r.failure_type)),
            }
        )
    return rows
