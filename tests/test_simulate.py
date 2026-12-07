"""Simulations: structure, determinism and plausible ranges at small repetition counts."""

from __future__ import annotations

import json
import random

import pytest

from agent_eval_harness import simulate
from agent_eval_harness.simulate import (
    Z95,
    coverage_grid,
    gate_power,
    harness_coverage,
    interval_runs,
    run_all,
)


def test_z95() -> None:
    assert pytest.approx(1.959964, abs=1e-6) == Z95


def test_task_rates_draw_from_a_beta_around_the_mean() -> None:
    rng = random.Random(1)
    rates = simulate._task_rates(rng, 2000, 0.7, 4.0)
    assert len(rates) == 2000 and all(0.0 <= r <= 1.0 for r in rates)
    assert sum(rates) / len(rates) == pytest.approx(0.7, abs=0.02)
    # A mean of exactly 0 or 1 has no spread.
    assert simulate._task_rates(rng, 3, 0.0, 4.0) == [0.0, 0.0, 0.0]
    assert simulate._task_rates(rng, 2, 1.0, 4.0) == [1.0, 1.0]


def test_counts_follow_the_rates() -> None:
    counts = simulate._counts(random.Random(2), [0.0, 1.0, 0.5], 40)
    assert [c.task_id for c in counts] == ["0", "1", "2"]
    assert counts[0].passes == 0 and counts[1].passes == 40 and 10 < counts[2].passes < 30
    assert {c.attempts for c in counts} == {40}


def test_coverage_grid() -> None:
    rows = coverage_grid(tasks=(5, 40), means=(0.02, 0.5, 0.98), reps=60)
    assert [(r["tasks"], r["true_rate"]) for r in rows] == [
        (5, 0.02),
        (5, 0.5),
        (5, 0.98),
        (40, 0.02),
        (40, 0.5),
        (40, 0.98),
    ]
    for r in rows:
        assert set(r) == {
            "tasks",
            "true_rate",
            "attempts",
            "reps",
            "coverage",
            "naive_wilson_coverage",
            "mean_width",
        }
        assert r["reps"] == 60 and r["attempts"] == 5
        assert 0.0 <= r["naive_wilson_coverage"] <= 1.0
        assert 0.0 < r["mean_width"] < 1.0
        assert 0.8 <= r["coverage"] <= 1.0
    by = {(r["tasks"], r["true_rate"]): r for r in rows}
    # More tasks, narrower intervals.
    assert by[(40, 0.5)]["mean_width"] < by[(5, 0.5)]["mean_width"]
    # Clustered tasks make the naive interval too narrow at p = 0.5.
    assert by[(40, 0.5)]["naive_wilson_coverage"] < by[(40, 0.5)]["coverage"]
    assert rows == coverage_grid(tasks=(5, 40), means=(0.02, 0.5, 0.98), reps=60)


def test_interval_runs() -> None:
    out = interval_runs(runs=25, tasks=30, attempts=4, mean=0.6)
    assert out["truth"] == 0.6 and out["tasks"] == 30 and out["attempts"] == 4
    assert [r["run"] for r in out["runs"]] == list(range(1, 26))
    for r in out["runs"]:
        assert 0.0 <= r["low"] <= r["rate"] <= r["high"] <= 1.0
        assert r["covered"] == (r["low"] <= 0.6 <= r["high"])
    assert out["coverage"] == sum(r["covered"] for r in out["runs"]) / 25
    assert out["coverage"] >= 0.8
    assert out == interval_runs(runs=25, tasks=30, attempts=4, mean=0.6)


def test_gate_power() -> None:
    out = gate_power(deltas=(0.0, 0.05, 0.2), tasks=30, reps=60)
    assert {k: out[k] for k in ("tasks", "attempts", "mean", "tolerance", "reps")} == {
        "tasks": 30,
        "attempts": 5,
        "mean": 0.8,
        "tolerance": 0.02,
        "reps": 60,
    }
    crn = out["curves"]["common_random_numbers"]
    ind = out["curves"]["independent_seeds"]
    assert [r["delta"] for r in crn] == [r["delta"] for r in ind] == [0.0, 0.05, 0.2]
    for row in crn + ind:
        assert 0.0 <= row["block_rate"] <= 1.0 and row["mean_mde"] >= 0.02
    # Shared seeds and no change: candidate equals baseline, no noise, never blocks.
    assert crn[0]["block_rate"] == 0.0 and crn[0]["mean_mde"] == pytest.approx(0.02)
    assert ind[0]["block_rate"] <= 0.1  # false alarms stay rare
    assert crn[-1]["block_rate"] >= 0.9 and ind[-1]["block_rate"] >= 0.6
    # Shared seeds cancel noise, so their MDE is smaller.
    assert crn[1]["mean_mde"] < ind[1]["mean_mde"]
    assert crn[0]["block_rate"] <= crn[1]["block_rate"] <= crn[2]["block_rate"]


def test_harness_coverage_runs_the_real_loop() -> None:
    out = harness_coverage(runs=2, attempts=2)
    assert out["profile"] == "fixture-reliable"
    assert out["tasks"] == 76 and out["attempts"] == 2
    assert [r["run"] for r in out["runs"]] == [1, 2]
    for r in out["runs"]:
        assert 0.0 <= r["low"] <= r["rate"] <= r["high"] <= 1.0
        assert 0.6 < r["task_mean_truth"] < 0.95
        assert r["covered_task_mean"] == (r["low"] <= r["task_mean_truth"] <= r["high"])
    assert out["coverage_of_task_mean"] in (0.0, 0.5, 1.0)
    assert out["note"].startswith("Truth is")


def test_run_all_is_json_serialisable(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []
    real = simulate.harness_coverage

    def small_harness(runs: int = 30, **_: object) -> dict[str, object]:
        calls.append(runs)
        return real(runs=runs, attempts=1)

    monkeypatch.setattr(simulate, "harness_coverage", small_harness)
    out = run_all(reps=20, harness_runs=1)
    assert set(out) == {"coverage_grid", "interval_runs", "gate_power", "harness_coverage"}
    assert calls == [1]
    assert len(out["coverage_grid"]) == 9 and out["gate_power"]["reps"] == 20
    assert len(out["interval_runs"]["runs"]) == 100
    json.dumps(out, allow_nan=False)
