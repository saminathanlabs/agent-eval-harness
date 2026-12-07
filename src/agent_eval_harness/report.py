"""Build ``report.json`` and ``report.md`` from a run plus the reference analyses.

The report is the single source for the dashboard and the gate's baseline. Every
section says where its numbers come from: ``simulated`` (fixture agents with
planted rates), ``recorded`` (τ-bench trajectories of real models) or
``human-labelled`` (PandaLM). Text that came from data is escaped in Markdown.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from pathlib import Path
from typing import Any

from agent_eval_harness import SCHEMA_VERSION, __version__
from agent_eval_harness.agreement import pandalm_agreement
from agent_eval_harness.metrics import completion_rate, cost_latency, per_task_table, task_counts
from agent_eval_harness.stats import (
    bootstrap_interval,
    estimate,
    paired_difference,
    pass_at_k,
    pass_hat_k,
)
from agent_eval_harness.suites import read_data_bytes
from agent_eval_harness.taubench import analyze as analyze_taubench
from agent_eval_harness.taubench import load_records
from agent_eval_harness.taxonomy import FAILURE_TYPES, TAU_FAILURE_TYPES
from agent_eval_harness.types import JSON, Result

REFERENCE_RUNS = [
    ("gpt-4o", "retail"),
    ("gpt-4o", "airline"),
    ("sonnet-35-new", "retail"),
    ("sonnet-35-new", "airline"),
]


def _finite(value: Any) -> Any:
    """JSON has no NaN or infinity; replace them with None everywhere."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: _finite(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [_finite(v) for v in value]
    return value


def suite_stats(
    results: list[Result], config: str, suite: str, attempts: int, resamples: int
) -> JSON:
    counts = task_counts(results, config, suite)
    if not counts:
        return {"tasks": 0}
    est = estimate(counts)
    boot = bootstrap_interval(counts, resamples=resamples, seed=2)
    k_max = min(c.attempts for c in counts)
    categories = {}
    for cat in sorted({r.category for r in results if r.config == config and r.suite == suite}):
        cc = task_counts(results, config, suite, cat)
        if cc:
            categories[cat] = estimate(cc).to_dict()
    rows = [r for r in results if r.config == config and r.suite == suite]
    return {
        "tasks": len(counts),
        "attempts_per_task": attempts,
        "estimate": est.to_dict(),
        "bootstrap": {"low": boot[0], "high": boot[1]},
        "pass_at_k": {str(k): pass_at_k(counts, k).to_dict() for k in (1, k_max)},
        "pass_hat_k": {str(k): pass_hat_k(counts, k).to_dict() for k in range(1, k_max + 1)},
        "categories": categories,
        "completion_rate": completion_rate(results, config, suite),
        "failure_types": dict(
            Counter(r.failure_type for r in rows if r.failure_type).most_common()
        ),
        "cost_latency": cost_latency(rows),
    }


def fixture_validation(report_configs: JSON, planted: JSON) -> JSON:
    """Does each 95% interval contain the planted true rate?"""
    out: JSON = {}
    for config, by_suite in planted.items():
        out[config] = {}
        for suite, rates in by_suite.items():
            stats = report_configs.get(config, {}).get("suites", {}).get(suite)
            if not stats or not stats.get("tasks"):
                continue
            truth = sum(rates.values()) / len(rates)
            est = stats["estimate"]
            out[config][suite] = {
                "planted": truth,
                "measured": est["rate"],
                "low": est["low"],
                "high": est["high"],
                "covered": est["low"] <= truth <= est["high"],
            }
    return out


def taxonomy_self_consistency(traces: list[JSON], results: list[Result]) -> JSON:
    """Fixture traces carry the failure type their planted mode should produce."""
    by_key = {(r.suite, r.task_id, r.config, r.attempt): r for r in results}
    agree = total = 0
    confusion: Counter[str] = Counter()
    for t in traces:
        expected = t.get("meta", {}).get("expected_failure_type", "absent")
        if expected == "absent":
            continue
        r = by_key[(t["suite"], t["task_id"], t["config"], t["attempt"])]
        total += 1
        if expected == r.failure_type:
            agree += 1
        else:
            confusion[f"{expected} -> {r.failure_type}"] += 1
    return {
        "agree": agree,
        "total": total,
        "mismatches": dict(confusion),
        "note": "self-consistency only: the fixture planted these failures",
    }


def reference_analyses(resamples: int) -> JSON:
    runs = {
        (m, d): load_records(
            read_data_bytes(f"taubench/{m}-{d}.jsonl").decode("utf-8").splitlines()
        )
        for m, d in REFERENCE_RUNS
    }
    labels = [
        json.loads(line)
        for line in read_data_bytes("pandalm/labels.jsonl").decode("utf-8").splitlines()
        if line
    ]
    return {
        "taubench": analyze_taubench(runs, resamples=resamples),
        "agreement": pandalm_agreement(labels, resamples=resamples),
    }


def build_report(
    run_dir: str | Path,
    resamples: int = 2000,
    reference: bool = True,
    simulation: JSON | None = None,
) -> JSON:
    run_dir = Path(run_dir)
    manifest: JSON = json.loads((run_dir / "manifest.json").read_text("utf-8"))
    results = [
        Result.from_dict(json.loads(line))
        for line in (run_dir / "results.jsonl").read_text("utf-8").splitlines()
        if line.strip()
    ]
    traces = [
        json.loads(line)
        for line in (run_dir / "traces.jsonl").read_text("utf-8").splitlines()
        if line.strip()
    ]
    attempts = int(manifest["config"]["attempts"])
    configs: JSON = {}
    order = manifest.get("agent_order") or sorted(manifest["agents"])
    for name in order:
        agent = manifest["agents"][name]
        rows = [r for r in results if r.config == name]
        all_counts = task_counts(results, name)
        configs[name] = {
            **agent,
            "suites": {
                s: suite_stats(results, name, s, attempts, resamples) for s in manifest["suites"]
            },
            "overall": estimate(all_counts).to_dict() if all_counts else None,
            "failure_types": dict(
                Counter(r.failure_type for r in rows if r.failure_type).most_common()
            ),
            "cost_latency": cost_latency(rows),
        }
    names = list(order)
    comparisons = []
    for other in names[1:]:
        for suite in manifest["suites"]:
            cand, base = task_counts(results, other, suite), task_counts(results, names[0], suite)
            if len(cand) >= 2 and len(base) >= 2:
                comparisons.append(
                    {
                        "candidate": other,
                        "baseline": names[0],
                        "suite": suite,
                        "difference": paired_difference(cand, base).to_dict(),
                    }
                )
    report: JSON = {
        "schema_version": SCHEMA_VERSION,
        "generated_by": f"agent-eval-harness {__version__}",
        "run": {
            k: manifest.get(k)
            for k in (
                "run_name",
                "config_hash",
                "suites",
                "git_commit",
                "python",
                "started_at",
                "finished_at",
                "jobs",
                "package_version",
                "spend_usd",
            )
        },
        "attempts_per_task": attempts,
        "agent_order": list(order),
        "configs": configs,
        "comparisons": comparisons,
        "tasks": per_task_table(results),
        "failure_type_definitions": FAILURE_TYPES,
        "tau_failure_type_definitions": TAU_FAILURE_TYPES,
    }
    if manifest.get("planted_rates"):
        report["fixture_validation"] = fixture_validation(configs, manifest["planted_rates"])
        report["taxonomy_self_consistency"] = taxonomy_self_consistency(traces, results)
    if reference:
        report.update(reference_analyses(resamples))
    if simulation is not None:
        report["simulation"] = simulation
    return _finite(report)  # type: ignore[no-any-return]


# Markdown ------------------------------------------------------------------------------

_MD_SPECIAL = {
    "\\": "\\\\",
    "|": "\\|",
    "*": "\\*",
    "_": "\\_",
    "`": "\\`",
    "[": "\\[",
    "]": "\\]",
    "<": "&lt;",
    ">": "&gt;",
    "&": "&amp;",
    "#": "\\#",
    "\n": " ",
}


def md(text: Any) -> str:
    """Escape untrusted text for a Markdown table cell or line."""
    return "".join(_MD_SPECIAL.get(ch, ch) for ch in str(text))


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{100 * x:.1f}%"


def _ci(e: JSON) -> str:
    return f"{_pct(e['rate'])} ({_pct(e['low'])} to {_pct(e['high'])})"


def render_markdown(report: JSON) -> str:
    lines = [
        "# Agent eval report",
        "",
        f"Generated by {md(report['generated_by'])}. Run {md(report['run']['run_name'])}, "
        f"config hash `{md(report['run']['config_hash'][:12])}`, "
        f"{report['attempts_per_task']} attempts per task.",
        "",
        "## What is real and what is simulated",
        "",
        "| Section | Source | What it shows |",
        "|---|---|---|",
    ]
    kinds = sorted({c["agent_kind"] for c in report["configs"].values()})
    lines.append(
        f"| Harness run | {md(', '.join(kinds))} agents | Harness behaviour; "
        "simulated agents have planted rates and are not models |"
    )
    if "taubench" in report:
        lines.append(
            "| τ-bench analysis | recorded trajectories of gpt-4o and "
            "claude-3.5-sonnet-20241022 | Real model behaviour |"
        )
        lines.append(
            "| Judge agreement | PandaLM, 999 items, 3 human annotators | "
            "Kappa method and two recorded LLM judges |"
        )
    lines += [
        "",
        "## Pass rate by configuration (95% clustered interval)",
        "",
        "| Config | Suite | Tasks | Pass rate (95% CI) | pass^k | Cost per attempt | "
        "Latency p50 / p95 |",
        "|---|---|---|---|---|---|---|",
    ]
    order = report.get("agent_order") or list(report["configs"])
    for name in order:
        c = report["configs"][name]
        for suite, s in c["suites"].items():
            if not s.get("tasks"):
                continue
            k = str(max(int(x) for x in s["pass_hat_k"]))
            cl = s["cost_latency"]
            lines.append(
                f"| {md(name)} | {md(suite)} | {s['tasks']} | {_ci(s['estimate'])} | "
                f"{_pct(s['pass_hat_k'][k]['mean'])} (k={k}) | "
                f"{cl['cost_per_attempt_usd']:.5f} USD ({md(','.join(cl['cost_basis']))}) | "
                f"{cl['latency_p50_ms']:.0f} / {cl['latency_p95_ms']:.0f} ms "
                f"({md(','.join(cl['latency_basis']))}) |"
            )
    if report.get("fixture_validation"):
        lines += [
            "",
            "## Interval check against planted truth (simulated agents)",
            "",
            "| Config | Suite | Planted | Measured (95% CI) | Contains truth |",
            "|---|---|---|---|---|",
        ]
        for name, by_suite in report["fixture_validation"].items():
            for suite, v in by_suite.items():
                lines.append(
                    f"| {md(name)} | {md(suite)} | {_pct(v['planted'])} | "
                    f"{_pct(v['measured'])} ({_pct(v['low'])} to {_pct(v['high'])}) | "
                    f"{'yes' if v['covered'] else 'no'} |"
                )
    lines += [
        "",
        "## Failure taxonomy (counts of failed attempts)",
        "",
        "| Type | " + " | ".join(md(n) for n in order) + " | Meaning |",
        "|---|" + "---|" * (len(report["configs"]) + 1),
    ]
    for t, meaning in report["failure_type_definitions"].items():
        counts = [str(report["configs"][n]["failure_types"].get(t, 0)) for n in order]
        if any(x != "0" for x in counts):
            lines.append(f"| {md(t)} | " + " | ".join(counts) + f" | {md(meaning)} |")
    if "taubench" in report:
        tb = report["taubench"]
        lines += [
            "",
            "## τ-bench: real models, recorded trajectories",
            "",
            f"Source: {md(tb['source'])}.",
            "",
            "| Model | Domain | Tasks × trials | Pass rate (95% CI) | pass^k (k = trials) |",
            "|---|---|---|---|---|",
        ]
        for run in tb["runs"].values():
            k = str(run["trials_per_task"])
            lines.append(
                f"| {md(run['model'])} | {md(run['domain'])} | {run['tasks']} × {k} | "
                f"{_ci(run['estimate'])} | {_pct(run['pass_hat_k'][k]['mean'])} |"
            )
        for domain, comp in tb["comparisons"].items():
            d = comp["difference"]
            lines.append("")
            lines.append(
                f"Paired difference on {md(domain)} ({md(comp['candidate'])} minus "
                f"{md(comp['baseline'])}, {d['n_tasks']} shared tasks): "
                f"{100 * d['mean']:+.1f} points (95% CI {100 * d['low']:+.1f} to "
                f"{100 * d['high']:+.1f})."
            )
    if "agreement" in report:
        ag = report["agreement"]
        lines += [
            "",
            "## Judge agreement on human labels (PandaLM)",
            "",
            "| Pair | Kappa (95% CI) | Raw agreement | Label |",
            "|---|---|---|---|",
        ]
        for name, v in ag["inter_annotator"].items():
            lines.append(
                f"| {md(name)} | {v['kappa']:.3f} ({v['low']:.3f} to {v['high']:.3f}) "
                f"| {_pct(v['observed'])} | {md(v['label'])} |"
            )
        for v in ag["judges"].values():
            lines.append(
                f"| {md(v['name'])} vs human majority | {v['kappa']:.3f} "
                f"({v['low']:.3f} to {v['high']:.3f}) | {_pct(v['observed'])} | "
                f"{md(v['label'])}, {'meets' if v['passes_bar'] else 'misses'} "
                f"the 0.6 bar |"
            )
    if "simulation" in report:
        sim = report["simulation"]
        lines += [
            "",
            "## Simulation checks (seeded)",
            "",
            "Coverage of the 95% task-clustered interval, next to a naive Wilson interval "
            "that treats attempts as independent.",
            "",
            "| Tasks | True rate | Coverage | Naive Wilson coverage | Mean width |",
            "|---|---|---|---|---|",
        ]
        for row in sim.get("coverage_grid", []):
            lines.append(
                f"| {row['tasks']} | {row['true_rate']:.2f} | {_pct(row['coverage'])} | "
                f"{_pct(row['naive_wilson_coverage'])} | {row['mean_width']:.3f} |"
            )
        power = sim.get("gate_power")
        if power:
            lines += [
                "",
                f"Gate block rate by true drop ({power['tasks']} tasks, "
                f"{power['attempts']} attempts, tolerance {power['tolerance']}):",
                "",
                "| True drop | Shared seeds | Independent seeds |",
                "|---|---|---|",
            ]
            crn = power["curves"]["common_random_numbers"]
            ind = power["curves"]["independent_seeds"]
            for a, b in zip(crn, ind, strict=True):
                lines.append(
                    f"| {a['delta']:.2f} | {_pct(a['block_rate'])} | {_pct(b['block_rate'])} |"
                )
    lines.append("")
    return "\n".join(lines)


def write_report(report: JSON, out_dir: str | Path) -> tuple[Path, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    jpath, mpath = out / "report.json", out / "report.md"
    jpath.write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8"
    )
    mpath.write_text(render_markdown(report), encoding="utf-8")
    return jpath, mpath
