"""The paired regression gate: its one rule, its input contract and its decision record."""

from __future__ import annotations

import json
import math
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from agent_eval_harness import SCHEMA_VERSION
from agent_eval_harness.cli import main
from agent_eval_harness.config import load_config, parse_config
from agent_eval_harness.gate import (
    EXIT_BLOCK,
    EXIT_INVALID,
    EXIT_PASS,
    MIN_COMPLETION,
    GateDecision,
    GateInputError,
    GateOptions,
    evaluate,
    load_json,
    make_baseline,
    step_summary,
)
from agent_eval_harness.runner import load_results, run
from agent_eval_harness.stats import Z80, t_ppf
from agent_eval_harness.types import (
    OUTCOME_EXCLUDED,
    OUTCOME_FAIL,
    OUTCOME_PASS,
    STATUS_COMPLETED,
    STATUS_PROVIDER_ERROR,
    Result,
)

REPO = Path(__file__).resolve().parents[1]
CONFIGS = REPO / "configs"
HASHES = {"s": "a" * 64}
SUITE_INFO_KEYS = {
    "baseline_rate",
    "candidate_rate",
    "difference",
    "tolerance",
    "mde_80",
    "mode",
    "blocked",
    "completion",
}


def _result(
    task_id: str,
    attempt: int,
    outcome: str,
    *,
    config: str = "cand",
    suite: str = "s",
    cost: float = 0.001,
    latency: float = 100.0,
) -> Result:
    status = STATUS_PROVIDER_ERROR if outcome == OUTCOME_EXCLUDED else STATUS_COMPLETED
    return Result(
        suite=suite,
        task_id=task_id,
        category="c",
        config=config,
        attempt=attempt,
        agent_kind="simulated",
        status=status,
        outcome=outcome,
        grader="checker",
        code="x",
        reason="",
        cost_usd=cost,
        cost_basis="projected",
        latency_ms=latency,
        latency_basis="simulated",
    )


def _run(
    config: str, passes: list[int], attempts: int = 10, suite: str = "s", **kw: Any
) -> list[Result]:
    """Task t<i> passes its first passes[i] attempts and fails the rest."""
    return [
        _result(
            f"t{i}", a, OUTCOME_PASS if a <= c else OUTCOME_FAIL, config=config, suite=suite, **kw
        )
        for i, c in enumerate(passes)
        for a in range(1, attempts + 1)
    ]


def _baseline(passes: list[int], attempts: int = 10, suite: str = "s") -> dict[str, Any]:
    hashes = {suite: HASHES.get(suite, "b" * 64)}
    return make_baseline(_run("base", passes, attempts, suite), "base", hashes)


def _gate(
    base_passes: list[int], cand_passes: list[int], attempts: int = 10, **options: Any
) -> GateDecision:
    return evaluate(
        _baseline(base_passes, attempts),
        _run("cand", cand_passes, attempts),
        "cand",
        HASHES,
        GateOptions(**options),
    )


# The rule --------------------------------------------------------------------------------


def test_identical_runs_pass() -> None:
    decision = _gate([10, 5, 0, 7], [10, 5, 0, 7])
    assert (decision.exit_code, decision.verdict) == (EXIT_PASS, "pass")
    assert decision.reasons == ["no suite dropped beyond the tolerance"]
    info = decision.suites["s"]
    assert set(info) == SUITE_INFO_KEYS
    assert info["baseline_rate"] == info["candidate_rate"] == pytest.approx(0.55)
    assert info["difference"]["mean"] == 0.0 and info["difference"]["se"] == 0.0
    assert info["difference"]["n_tasks"] == 4
    assert info["mde_80"] == pytest.approx(0.02)  # no noise: the MDE is the tolerance
    assert info["tolerance"] == 0.02 and info["mode"] == "regression"
    assert info["blocked"] is False and info["completion"] == 1.0


@pytest.mark.parametrize(
    ("tolerance", "blocked"), [(0.02, True), (0.0999, True), (0.1, False), (0.2, False)]
)
def test_uniform_drop_blocks_exactly_beyond_the_tolerance(tolerance: float, blocked: bool) -> None:
    # Every task drops from 10/10 to 9/10: d = -0.1 on every task and SE = 0.
    decision = _gate([10] * 4, [9] * 4, tolerance=tolerance)
    assert decision.suites["s"]["blocked"] is blocked
    assert decision.exit_code == (EXIT_BLOCK if blocked else EXIT_PASS)
    assert decision.verdict == ("block" if blocked else "pass")


def test_noisy_drop_is_judged_by_the_optimistic_end() -> None:
    # d = (-0.2, 0, -0.2, 0): mean -0.1, SE = sqrt(0.04 / 12), t on 3 df = 3.1824.
    decision = _gate([10] * 4, [8, 10, 8, 10])
    diff = decision.suites["s"]["difference"]
    se = math.sqrt(0.04 / 12)
    assert diff["mean"] == pytest.approx(-0.1)
    assert diff["se"] == pytest.approx(se)
    assert round(diff["critical"], 4) == 3.1824
    assert diff["mean"] + diff["critical"] * se > -0.02  # optimistic end is above -tolerance
    assert decision.exit_code == EXIT_PASS
    assert decision.suites["s"]["mde_80"] == pytest.approx(0.02 + (diff["critical"] + Z80) * se)


def test_non_inferiority_blocks_unless_the_pessimistic_end_clears() -> None:
    noisy = _gate([10] * 4, [8, 10, 8, 10], mode="non_inferiority")
    assert noisy.exit_code == EXIT_BLOCK and noisy.suites["s"]["mode"] == "non_inferiority"
    assert noisy.reasons[0].startswith("s: pass rate changed by -0.100 (95% CI -0.284 to +0.084)")
    same = _gate([10, 5, 0, 7], [10, 5, 0, 7], mode="non_inferiority")
    assert same.exit_code == EXIT_PASS  # lower end 0 > -0.02
    # d = -0.1 with no noise: a tolerance just above 0.1 clears, one just below blocks.
    edge = _gate([10] * 4, [9] * 4, mode="non_inferiority", tolerance=0.1 + 1e-12)
    assert edge.exit_code == EXIT_PASS
    worse = _gate([10] * 4, [9] * 4, mode="non_inferiority", tolerance=0.0999)
    assert worse.exit_code == EXIT_BLOCK


def test_an_improvement_never_blocks() -> None:
    assert _gate([3, 4, 5, 6], [9, 9, 10, 10]).exit_code == EXIT_PASS
    assert _gate([3, 4, 5, 6], [9, 9, 10, 10], mode="non_inferiority").exit_code == EXIT_PASS


@settings(max_examples=60, deadline=None)
@given(
    st.integers(2, 10).flatmap(
        lambda n: st.tuples(
            st.integers(1, 6).flatmap(
                lambda k: st.tuples(
                    st.just(k),
                    st.lists(st.integers(0, k), min_size=n, max_size=n),
                    st.lists(st.integers(0, k), min_size=n, max_size=n),
                )
            ),
            st.sampled_from([0.0, 0.02, 0.05, 0.1]),
        )
    )
)
def test_block_iff_mean_plus_t_se_below_minus_tolerance(
    case: tuple[tuple[int, list[int], list[int]], float],
) -> None:
    (k, base, cand), tolerance = case
    n = len(base)
    d = [(c - b) / k for b, c in zip(base, cand, strict=True)]
    mean = sum(d) / n
    se = math.sqrt(sum((x - mean) ** 2 for x in d) / (n * (n - 1)))
    upper = mean + t_ppf(0.975, n - 1) * se
    lower = mean - t_ppf(0.975, n - 1) * se
    assume(abs(upper + tolerance) > 1e-9 and abs(lower + tolerance) > 1e-9)
    regression = _gate(base, cand, attempts=k, tolerance=tolerance)
    assert (regression.exit_code == EXIT_BLOCK) == (upper < -tolerance)
    ni = _gate(base, cand, attempts=k, tolerance=tolerance, mode="non_inferiority")
    assert (ni.exit_code == EXIT_BLOCK) == (not lower > -tolerance)


def test_one_blocked_suite_blocks_the_change() -> None:
    hashes = {"s": "a" * 64, "u": "c" * 64}
    base_rows = _run("base", [10] * 4) + _run("base", [5, 6, 7, 8], suite="u")
    cand_rows = _run("cand", [5] * 4) + _run("cand", [5, 6, 7, 8], suite="u")
    decision = evaluate(make_baseline(base_rows, "base", hashes), cand_rows, "cand", hashes)
    assert decision.exit_code == EXIT_BLOCK
    assert decision.suites["s"]["blocked"] is True and decision.suites["u"]["blocked"] is False
    assert len(decision.reasons) == 1 and decision.reasons[0].startswith("s: ")
    assert "tolerance of -0.02" in decision.reasons[0]


# Cost and latency ceilings -----------------------------------------------------------------


def test_cost_per_attempt_ceiling() -> None:
    base = _baseline([10, 5, 0, 7])
    cand = _run("cand", [10, 5, 0, 7], cost=0.002)
    over = evaluate(base, cand, "cand", HASHES, GateOptions(max_cost_per_attempt_usd=0.001))
    assert over.exit_code == EXIT_BLOCK and over.verdict == "block"
    assert over.reasons == ["cost per attempt 0.002000 USD is above the ceiling 0.001"]
    under = evaluate(base, cand, "cand", HASHES, GateOptions(max_cost_per_attempt_usd=0.002))
    assert under.exit_code == EXIT_PASS


def test_latency_p95_ceiling() -> None:
    base = _baseline([10, 5, 0, 7])
    cand = _run("cand", [10, 5, 0, 7], latency=250.0)
    over = evaluate(base, cand, "cand", HASHES, GateOptions(max_latency_p95_ms=200.0))
    assert over.exit_code == EXIT_BLOCK
    assert over.reasons == ["latency p95 250.0 ms is above the ceiling 200.0 ms"]
    assert (
        evaluate(base, cand, "cand", HASHES, GateOptions(max_latency_p95_ms=250.0)).exit_code
        == EXIT_PASS
    )


def test_ceilings_add_to_a_statistical_block() -> None:
    decision = evaluate(
        _baseline([10] * 4),
        _run("cand", [0] * 4, cost=1.0, latency=9e3),
        "cand",
        HASHES,
        GateOptions(max_cost_per_attempt_usd=0.5, max_latency_p95_ms=10.0),
    )
    assert decision.exit_code == EXIT_BLOCK and len(decision.reasons) == 3


# Invalid input (exit 2) --------------------------------------------------------------------


@pytest.mark.parametrize(
    "change",
    [
        {"schema_version": SCHEMA_VERSION + 1},
        {"schema_version": None},
        {"kind": "report"},
        {"kind": None},
    ],
)
def test_unknown_schema_or_kind(change: dict[str, Any]) -> None:
    baseline = {**_baseline([10, 5]), **change}
    with pytest.raises(GateInputError, match="unknown schema or kind"):
        evaluate(baseline, _run("cand", [10, 5]), "cand", HASHES)


@pytest.mark.parametrize("baseline", [[], [1, 2], "baseline", None, 3])
def test_a_baseline_that_is_not_an_object(baseline: Any) -> None:
    with pytest.raises(GateInputError, match="unknown schema or kind"):
        evaluate(baseline, _run("cand", [10, 5]), "cand", HASHES)


@pytest.mark.parametrize("drop", ["tasks", "suite_hashes"])
def test_a_baseline_missing_its_tasks_or_hashes(drop: str) -> None:
    baseline = _baseline([10, 5])
    del baseline[drop]
    with pytest.raises(GateInputError, match="missing tasks or suite_hashes"):
        evaluate(baseline, _run("cand", [10, 5]), "cand", HASHES)


@pytest.mark.parametrize(
    "rows",
    [
        [{"task_id": "t0", "attempts": 10}, {"task_id": "t1", "passes": 1, "attempts": 10}],
        [
            {"task_id": "t0", "passes": 11, "attempts": 10},
            {"task_id": "t1", "passes": 1, "attempts": 10},
        ],
        [{"task_id": "t0", "passes": None, "attempts": 10}],
        [["t0", 1, 10]],
    ],
)
def test_malformed_baseline_rows(rows: list[Any]) -> None:
    baseline = _baseline([10, 5])
    baseline["tasks"]["s"] = rows
    with pytest.raises(GateInputError, match="malformed baseline task rows"):
        evaluate(baseline, _run("cand", [10, 5]), "cand", HASHES)


def test_unknown_mode() -> None:
    with pytest.raises(GateInputError, match="unknown gate mode 'superiority'"):
        _gate([10, 5], [10, 5], mode="superiority")


def test_suite_hash_mismatch() -> None:
    with pytest.raises(GateInputError, match="s: suite hash differs"):
        evaluate(_baseline([10, 5]), _run("cand", [10, 5]), "cand", {"s": "f" * 64})
    with pytest.raises(GateInputError, match="suite hash differs"):
        evaluate(_baseline([10, 5]), _run("cand", [10, 5]), "cand", {})


def test_completion_below_95_percent() -> None:
    # 4 tasks x 10 attempts; 3 errored attempts is 92.5% completion.
    cand = _run("cand", [10, 5, 0, 7])
    for i in range(3):
        cand[i * 10] = _result(f"t{i}", 1, OUTCOME_EXCLUDED)
    with pytest.raises(GateInputError, match=r"completion 92\.5% is below 95%"):
        evaluate(_baseline([10, 5, 0, 7]), cand, "cand", HASHES)
    assert MIN_COMPLETION == 0.95


def test_a_missing_candidate_config_is_not_a_pass() -> None:
    with pytest.raises(GateInputError, match=r"completion 0\.0% is below"):
        evaluate(_baseline([10, 5]), _run("other", [10, 5]), "cand", HASHES)


def test_different_task_sets() -> None:
    with pytest.raises(GateInputError, match="cover different tasks"):
        evaluate(_baseline([10, 5, 3]), _run("cand", [10, 5]), "cand", HASHES)
    with pytest.raises(GateInputError, match="cover different tasks"):
        evaluate(_baseline([10, 5]), _run("cand", [10, 5, 3]), "cand", HASHES)


def test_unequal_attempts_per_task() -> None:
    with pytest.raises(GateInputError, match=r"attempts per task differ \(\[5, 6\]\)"):
        evaluate(_baseline([5, 2], attempts=5), _run("cand", [5, 2], attempts=6), "cand", HASHES)
    ragged = [*_run("cand", [5, 2], attempts=5), _result("t0", 6, OUTCOME_PASS)]
    with pytest.raises(GateInputError, match="attempts per task differ"):
        evaluate(_baseline([5, 2], attempts=5), ragged, "cand", HASHES)


def test_one_errored_attempt_does_not_break_the_design() -> None:
    # 2 tasks x 10 attempts with one provider error: 95% complete, same design (k = 10).
    cand = [r for r in _run("cand", [10, 5]) if not (r.task_id == "t0" and r.attempt == 10)]
    cand.append(_result("t0", 10, OUTCOME_EXCLUDED))
    decision = evaluate(_baseline([10, 5]), cand, "cand", HASHES)
    assert decision.exit_code == EXIT_PASS
    assert decision.suites["s"]["completion"] == pytest.approx(0.95)


def test_a_single_shared_task_cannot_be_judged() -> None:
    with pytest.raises(GateInputError, match="at least two tasks"):
        _gate([10], [10])


def test_load_json(tmp_path: Path) -> None:
    good = tmp_path / "good.json"
    good.write_text('{"kind": "baseline"}', encoding="utf-8")
    assert load_json(good) == {"kind": "baseline"}
    assert load_json(str(good)) == {"kind": "baseline"}
    with pytest.raises(GateInputError, match="missing file"):
        load_json(tmp_path / "absent.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(GateInputError, match="not valid JSON"):
        load_json(bad)


def test_gate_input_error_is_a_value_error() -> None:
    assert issubclass(GateInputError, ValueError)
    assert (EXIT_PASS, EXIT_BLOCK, EXIT_INVALID) == (0, 1, 2)


# Baseline and decision records -------------------------------------------------------------


def test_make_baseline_records_counts_and_context() -> None:
    rows = _run("base", [10, 5], attempts=10) + _run("other", [1, 1])
    rows[3] = _result("t0", 4, OUTCOME_EXCLUDED, config="base")
    manifest = {
        "run_name": "r",
        "config_hash": "h",
        "git_commit": None,
        "package_version": "0.1.0",
        "ignored": 1,
    }
    baseline = make_baseline(rows, "base", {"s": "a" * 64, "unused": "z"}, manifest)
    assert baseline["schema_version"] == SCHEMA_VERSION and baseline["kind"] == "baseline"
    assert baseline["config"] == "base"
    assert baseline["suite_hashes"] == {"s": "a" * 64}
    assert baseline["completion"] == {"s": pytest.approx(19 / 20)}
    assert baseline["tasks"]["s"] == [
        {"task_id": "s/t0", "passes": 9, "attempts": 9},
        {"task_id": "s/t1", "passes": 5, "attempts": 10},
    ]
    assert baseline["cost_latency"]["attempts"] == 19
    assert baseline["run"] == {
        "run_name": "r",
        "config_hash": "h",
        "git_commit": None,
        "package_version": "0.1.0",
    }
    assert make_baseline(rows, "base", {"s": "x"})["run"]["run_name"] is None
    with pytest.raises(GateInputError, match="no results for configuration 'nope'"):
        make_baseline(rows, "nope", HASHES)


def test_decision_to_dict_is_json() -> None:
    decision = _gate([10] * 4, [9] * 4)
    data = decision.to_dict()
    assert set(data) == {"schema_version", "exit_code", "verdict", "reasons", "suites"}
    assert data["schema_version"] == SCHEMA_VERSION and data["exit_code"] == EXIT_BLOCK
    assert json.loads(json.dumps(data, allow_nan=False)) == data


def test_step_summary() -> None:
    passed = step_summary(_gate([10, 5, 0, 7], [10, 5, 0, 7]))
    assert passed.startswith("## Gate passed\n")
    assert "| s | 0.550 | 0.550 | +0.000 | +0.000 to +0.000 | 0.020 | no |" in passed
    assert passed.endswith("- no suite dropped beyond the tolerance\n")
    blocked = step_summary(_gate([10] * 4, [9] * 4))
    assert blocked.startswith("## Gate blocked this change\n")
    assert "| s | 1.000 | 0.900 | -0.100 | -0.100 to -0.100 | 0.020 | yes |" in blocked
    # A decision with no suites (cost ceiling only) still renders.
    empty = step_summary(GateDecision(EXIT_BLOCK, "block", ["cost"]))
    assert "- cost" in empty and "| Suite |" in empty


# End to end on real offline runs -----------------------------------------------------------


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[str, Any]]:
    """The reliable baseline, a no-op candidate and a planted regression, run once."""
    root = tmp_path_factory.mktemp("gate-runs")
    base_config = parse_config(
        {
            "schema_version": 1,
            "name": "gate-base",
            "suites": ["ops", "bfcl"],
            "attempts": 5,
            "seed": 20261207,
            "fault_rate": 0.1,
            "concurrency": 8,
            "output_dir": str(root / "base"),
            "agents": [{"name": "reliable", "provider": "fixture", "profile": "fixture-reliable"}],
        },
        env={},
    )
    manifest = run(base_config)
    hashes = {s: info["sha256"] for s, info in manifest["suites"].items()}
    baseline = make_baseline(
        load_results(root / "base" / "results.jsonl"), "reliable", hashes, manifest
    )
    (root / "baseline.json").write_text(json.dumps(baseline), encoding="utf-8")
    out: dict[str, Any] = {"root": root, "baseline": baseline, "hashes": hashes}
    for name in ("gate-noop", "gate-regressed"):
        config = load_config(CONFIGS / f"{name}.yaml", {"AEH_OUTPUT_DIR": str(root / name)})
        out[name] = run(config)
    yield out


def _decide(runs: dict[str, Any], name: str, **options: Any) -> GateDecision:
    hashes = {s: i["sha256"] for s, i in runs[name]["suites"].items()}
    results = load_results(runs["root"] / name / "results.jsonl")
    return evaluate(runs["baseline"], results, "candidate", hashes, GateOptions(**options))


def test_a_no_op_change_passes(runs: dict[str, Any]) -> None:
    decision = _decide(runs, "gate-noop")
    assert decision.exit_code == EXIT_PASS
    assert set(decision.suites) == {"ops", "bfcl"}
    for info in decision.suites.values():
        assert set(info) == SUITE_INFO_KEYS
        assert info["completion"] == 1.0 and info["blocked"] is False
        assert info["difference"]["n_tasks"] in (36, 40)
        assert 0.0 < info["difference"]["se"] < 0.1
        assert info["mde_80"] > info["tolerance"]


def test_a_planted_regression_blocks(runs: dict[str, Any]) -> None:
    decision = _decide(runs, "gate-regressed")
    assert decision.exit_code == EXIT_BLOCK and decision.verdict == "block"
    assert all(info["blocked"] for info in decision.suites.values())
    for info in decision.suites.values():
        d = info["difference"]
        assert -0.2 < d["mean"] < -0.05
        assert d["mean"] + d["critical"] * d["se"] < -0.02
        assert info["candidate_rate"] < info["baseline_rate"]
    assert len(decision.reasons) == 2
    json.dumps(decision.to_dict(), allow_nan=False)


def test_a_changed_suite_is_invalid(runs: dict[str, Any]) -> None:
    results = load_results(runs["root"] / "gate-noop" / "results.jsonl")
    hashes = {**runs["hashes"], "ops": "0" * 64}
    with pytest.raises(GateInputError, match="ops: suite hash differs"):
        evaluate(runs["baseline"], results, "candidate", hashes)


def test_cli_exit_codes_for_malformed_baselines(runs: dict[str, Any], tmp_path: Path) -> None:
    run_dir = str(runs["root"] / "gate-noop")
    for name, text in (
        ("no-tasks.json", '{"schema_version": 1, "kind": "baseline"}'),
        ("list.json", "[1, 2]"),
        ("broken.json", "{"),
    ):
        path = tmp_path / name
        path.write_text(text, encoding="utf-8")
        assert (
            main(["gate", "--baseline", str(path), "--run-dir", run_dir, "--config", "candidate"])
            == EXIT_INVALID
        )
    assert (
        main(
            [
                "gate",
                "--baseline",
                str(runs["root"] / "baseline.json"),
                "--run-dir",
                run_dir,
                "--config",
                "candidate",
            ]
        )
        == EXIT_PASS
    )
