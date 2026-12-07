"""Paired regression gate.

The rule (the only one): with d_i the candidate's pass rate on task i minus
the baseline's, block (exit 1) if and only if mean(d) + t·SE_d < −τ. In words:
block when even the optimistic end of the 95% interval of the change is a drop
larger than the tolerance τ. ``non_inferiority`` is stricter: it blocks unless
the pessimistic end is above −τ.

The gate never returns 0 on bad input (exit 2): unknown schema, suite hash
mismatch, unequal attempts per task, low completion or missing tasks.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent_eval_harness import SCHEMA_VERSION
from agent_eval_harness.metrics import completion_rate, cost_latency, task_counts
from agent_eval_harness.stats import TaskCount, minimum_detectable_effect, paired_difference
from agent_eval_harness.types import JSON, Result

EXIT_PASS, EXIT_BLOCK, EXIT_INVALID = 0, 1, 2
MIN_COMPLETION = 0.95


class GateInputError(ValueError):
    """The gate's inputs break its contract (exit 2)."""


@dataclass
class GateOptions:
    tolerance: float = 0.02
    mode: str = "regression"
    max_cost_per_attempt_usd: float | None = None
    max_latency_p95_ms: float | None = None


@dataclass
class GateDecision:
    exit_code: int
    verdict: str
    reasons: list[str] = field(default_factory=list)
    suites: dict[str, JSON] = field(default_factory=dict)

    def to_dict(self) -> JSON:
        return {
            "schema_version": SCHEMA_VERSION,
            "exit_code": self.exit_code,
            "verdict": self.verdict,
            "reasons": self.reasons,
            "suites": self.suites,
        }


def make_baseline(
    results: list[Result],
    config: str,
    suite_hashes: dict[str, str],
    run_manifest: JSON | None = None,
) -> JSON:
    """Per-task counts of one configuration, the gate's reference point."""
    suites = sorted({r.suite for r in results if r.config == config})
    if not suites:
        raise GateInputError(f"no results for configuration {config!r}")
    return {
        "schema_version": SCHEMA_VERSION,
        "kind": "baseline",
        "config": config,
        "suite_hashes": {s: suite_hashes[s] for s in suites},
        "completion": {s: completion_rate(results, config, s) for s in suites},
        "tasks": {
            s: [
                {"task_id": c.task_id, "passes": c.passes, "attempts": c.attempts}
                for c in task_counts(results, config, s)
            ]
            for s in suites
        },
        "cost_latency": cost_latency([r for r in results if r.config == config]),
        "run": {
            k: (run_manifest or {}).get(k)
            for k in ("run_name", "config_hash", "git_commit", "package_version")
        },
    }


def _counts(rows: list[Any]) -> list[TaskCount]:
    return [TaskCount(str(r["task_id"]), int(r["passes"]), int(r["attempts"])) for r in rows]


def evaluate(
    baseline: JSON,
    results: list[Result],
    config: str,
    suite_hashes: dict[str, str],
    options: GateOptions | None = None,
) -> GateDecision:
    options = options or GateOptions()
    if (
        not isinstance(baseline, dict)
        or baseline.get("schema_version") != SCHEMA_VERSION
        or baseline.get("kind") != "baseline"
    ):
        raise GateInputError("baseline: unknown schema or kind")
    if not isinstance(baseline.get("tasks"), dict) or not isinstance(
        baseline.get("suite_hashes"), dict
    ):
        raise GateInputError("baseline: missing tasks or suite_hashes")
    if options.mode not in {"regression", "non_inferiority"}:
        raise GateInputError(f"unknown gate mode {options.mode!r}")
    decision = GateDecision(EXIT_PASS, "pass")
    for suite, base_rows in sorted(baseline["tasks"].items()):
        if suite_hashes.get(suite) != baseline["suite_hashes"].get(suite):
            raise GateInputError(
                f"{suite}: suite hash differs from the baseline's; "
                "re-run the baseline on the same tasks"
            )
        completion = completion_rate(results, config, suite)
        if completion < MIN_COMPLETION:
            raise GateInputError(
                f"{suite}: completion {completion:.1%} is below "
                f"{MIN_COMPLETION:.0%}; too many attempts errored to judge"
            )
        cand = task_counts(results, config, suite)
        try:
            base = _counts(base_rows)
        except (KeyError, TypeError, ValueError) as exc:
            raise GateInputError(f"{suite}: malformed baseline task rows ({exc})") from None
        if {c.task_id for c in cand} != {b.task_id for b in base}:
            raise GateInputError(f"{suite}: candidate and baseline cover different tasks")
        # Compare the design (attempts scheduled per task), not graded counts: an attempt
        # excluded for a provider or harness error lowers one task's graded count, and the
        # completion check above already bounds how many of those there may be.
        attempts = {max(c.attempts for c in cand), max(b.attempts for b in base)}
        if len(attempts) != 1:
            raise GateInputError(
                f"{suite}: attempts per task differ ({sorted(attempts)}); "
                "the paired rule needs equal attempts"
            )
        if len(base) < 2:
            raise GateInputError(f"{suite}: a paired comparison needs at least two tasks")
        diff = paired_difference(cand, base)
        se = 0.0 if math.isnan(diff.se) else diff.se
        upper = diff.mean + diff.critical * se
        lower = diff.mean - diff.critical * se
        mde = minimum_detectable_effect(se, diff.n_tasks, options.tolerance)
        if options.mode == "regression":
            blocked = upper < -options.tolerance
        else:
            blocked = not lower > -options.tolerance
        info: JSON = {
            "baseline_rate": sum(b.rate for b in base) / len(base),
            "candidate_rate": sum(c.rate for c in cand) / len(cand),
            "difference": diff.to_dict(),
            "tolerance": options.tolerance,
            "mde_80": mde,
            "mode": options.mode,
            "blocked": blocked,
            "completion": completion,
        }
        decision.suites[suite] = info
        if blocked:
            decision.exit_code, decision.verdict = EXIT_BLOCK, "block"
            decision.reasons.append(
                f"{suite}: pass rate changed by {diff.mean:+.3f} (95% CI {lower:+.3f} to "
                f"{upper:+.3f}), beyond the tolerance of -{options.tolerance:.2f}"
            )
    rows = [r for r in results if r.config == config]
    cl = cost_latency(rows)
    if (
        options.max_cost_per_attempt_usd is not None
        and cl.get("cost_per_attempt_usd", 0.0) > options.max_cost_per_attempt_usd
    ):
        decision.exit_code, decision.verdict = EXIT_BLOCK, "block"
        decision.reasons.append(
            f"cost per attempt {cl['cost_per_attempt_usd']:.6f} USD is above "
            f"the ceiling {options.max_cost_per_attempt_usd}"
        )
    if (
        options.max_latency_p95_ms is not None
        and cl.get("latency_p95_ms", 0.0) > options.max_latency_p95_ms
    ):
        decision.exit_code, decision.verdict = EXIT_BLOCK, "block"
        decision.reasons.append(
            f"latency p95 {cl['latency_p95_ms']} ms is above the ceiling "
            f"{options.max_latency_p95_ms} ms"
        )
    if not decision.reasons:
        decision.reasons.append("no suite dropped beyond the tolerance")
    return decision


def step_summary(decision: GateDecision) -> str:
    """Markdown for the GitHub Actions job summary (all values are numbers or fixed text)."""
    head = "Gate passed" if decision.exit_code == EXIT_PASS else "Gate blocked this change"
    lines = [
        f"## {head}",
        "",
        "| Suite | Baseline | Candidate | Change | 95% CI | MDE (80%) | Blocked |",
        "|---|---|---|---|---|---|---|",
    ]
    for suite, s in decision.suites.items():
        d = s["difference"]
        se = 0.0 if math.isnan(d["se"]) else d["se"]
        lines.append(
            f"| {suite} | {s['baseline_rate']:.3f} | {s['candidate_rate']:.3f} | "
            f"{d['mean']:+.3f} | {d['mean'] - d['critical'] * se:+.3f} to "
            f"{d['mean'] + d['critical'] * se:+.3f} | {s['mde_80']:.3f} | "
            f"{'yes' if s['blocked'] else 'no'} |"
        )
    lines += ["", *[f"- {r}" for r in decision.reasons]]
    return "\n".join(lines) + "\n"


def load_json(path: str | Path) -> JSON:
    try:
        data: JSON = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise GateInputError(f"missing file {path}") from None
    except json.JSONDecodeError as exc:
        raise GateInputError(f"{path}: not valid JSON ({exc.msg})") from None
    return data
