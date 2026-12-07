"""Statistics: hand-computed values, the published estimators and a few properties."""

from __future__ import annotations

import itertools
import math
from statistics import NormalDist

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from agent_eval_harness.stats import (
    Z80,
    Difference,
    Estimate,
    TaskCount,
    betainc,
    bootstrap_interval,
    clustered_se,
    critical_value,
    estimate,
    mean_interval,
    minimum_detectable_effect,
    paired_difference,
    pass_at_k,
    pass_at_k_task,
    pass_hat_k,
    pass_hat_k_task,
    percentile,
    t_cdf,
    t_ppf,
    wilson,
)


def _counts(*pairs: tuple[int, int]) -> list[TaskCount]:
    return [TaskCount(f"t{i}", c, k) for i, (c, k) in enumerate(pairs)]


# TaskCount ---------------------------------------------------------------------------------

def test_task_count_rate() -> None:
    assert TaskCount("a", 3, 4).rate == 0.75
    assert TaskCount("a", 0, 1).rate == 0.0


@pytest.mark.parametrize(("passes", "attempts"), [(1, 0), (0, 0), (-1, 3), (4, 3), (0, -2)])
def test_task_count_rejects_impossible_counts(passes: int, attempts: int) -> None:
    with pytest.raises(ValueError, match="invalid count for x"):
        TaskCount("x", passes, attempts)


# Incomplete beta, t distribution -----------------------------------------------------------

@pytest.mark.parametrize(("a", "b", "x", "expected"), [
    (1.0, 1.0, 0.3, 0.3),                           # uniform: I_x(1,1) = x
    (3.0, 1.0, 0.5, 0.125),                         # I_x(a,1) = x^a
    (1.0, 4.0, 0.3, 1 - 0.7**4),                    # I_x(1,b) = 1 - (1-x)^b
    (2.0, 3.0, 0.4, 0.5248),                        # P(Bin(4, 0.4) >= 2)
    (0.5, 0.5, 0.25, 1 / 3),                        # (2/pi) asin(sqrt x)
    (5.0, 5.0, 0.5, 0.5),                           # symmetric at the midpoint
    (10.0, 2.0, 0.9, 0.9**11 + 11 * 0.9**10 * 0.1),  # P(Bin(11, 0.9) >= 10)
])
def test_betainc_known_values(a: float, b: float, x: float, expected: float) -> None:
    assert betainc(a, b, x) == pytest.approx(expected, abs=1e-10)


def test_betainc_edges_and_symmetry() -> None:
    assert betainc(2.0, 3.0, 0.0) == 0.0
    assert betainc(2.0, 3.0, -1.0) == 0.0
    assert betainc(2.0, 3.0, 1.0) == 1.0
    assert betainc(2.0, 3.0, 1.5) == 1.0
    for a, b, x in [(2.5, 7.0, 0.2), (7.0, 2.5, 0.9), (0.7, 3.0, 0.6), (40.0, 30.0, 0.55)]:
        assert betainc(a, b, x) == pytest.approx(1.0 - betainc(b, a, 1.0 - x), abs=1e-12)


def test_t_cdf_known_values() -> None:
    assert t_cdf(0.0, 5) == 0.5
    # One degree of freedom is the Cauchy distribution: F(t) = 1/2 + atan(t)/pi.
    for t in (-3.0, -0.5, 1.0, 4.0):
        assert t_cdf(t, 1) == pytest.approx(0.5 + math.atan(t) / math.pi, abs=1e-12)
    assert t_cdf(2.2281388519863867, 10) == pytest.approx(0.975, abs=1e-10)
    with pytest.raises(ValueError, match="degrees of freedom"):
        t_cdf(1.0, 0)


@pytest.mark.parametrize(("p", "df", "expected", "places"), [
    (0.975, 10, 2.2281, 4),
    (0.975, 1, 12.706, 3),
    (0.975, 2, 4.3027, 4),
    (0.95, 5, 2.0150, 4),
    (0.995, 30, 2.7500, 4),
    (0.975, 3, 3.1824, 4),
])
def test_t_ppf_table_values(p: float, df: float, expected: float, places: int) -> None:
    assert round(t_ppf(p, df), places) == expected


def test_t_ppf_symmetry_limits_and_errors() -> None:
    assert t_ppf(0.5, 7) == 0.0
    assert t_ppf(0.025, 10) == pytest.approx(-t_ppf(0.975, 10), abs=1e-12)
    # Many degrees of freedom: the normal quantile.
    assert t_ppf(0.975, 1e9) == pytest.approx(NormalDist().inv_cdf(0.975), abs=1e-6)
    # A quantile beyond 1e8 is reported as infinity rather than searched forever.
    assert t_ppf(1 - 1e-12, 1) == math.inf
    for bad in (0.0, 1.0, -0.1, 1.5):
        with pytest.raises(ValueError, match="p must be in"):
            t_ppf(bad, 5)


def test_critical_value() -> None:
    assert critical_value(11) == pytest.approx(2.2281388, abs=1e-6)
    assert critical_value(4, 0.90) == pytest.approx(2.3534, abs=1e-4)
    # Fewer than two tasks has no degrees of freedom: the normal value.
    assert critical_value(1) == pytest.approx(1.959964, abs=1e-6)
    assert critical_value(0) == critical_value(1)
    assert pytest.approx(0.8416212, abs=1e-7) == Z80


# Wilson, clustered SE, estimate ------------------------------------------------------------

def test_wilson_hand_computed() -> None:
    low, high = wilson(0.8, 10, 1.96)
    assert round(low, 4) == 0.4902 and round(high, 4) == 0.9433
    low, high = wilson(0.0, 10, 1.96)
    assert low == 0.0 and round(high, 4) == 0.2775
    low, high = wilson(1.0, 10, 1.96)
    assert round(low, 4) == 0.7225 and high == 1.0
    assert wilson(0.5, 0, 1.96) == (0.0, 1.0)
    assert wilson(0.5, -3, 1.96) == (0.0, 1.0)


def test_clustered_se() -> None:
    assert clustered_se([1.0, 0.0]) == pytest.approx(0.5)
    assert clustered_se([0.2, 0.4, 0.6]) == pytest.approx(math.sqrt(0.08 / 6))
    assert clustered_se([0.3] * 5) == 0.0
    assert math.isnan(clustered_se([0.5]))
    assert math.isnan(clustered_se([]))


def test_estimate_hand_computed() -> None:
    # Rates 1, 0.5, 0, 0.5 over 2 attempts each: p = 0.5, SE^2 = 0.5 / 12,
    # n_eff = 0.25 / SE^2 = 6 (inside [4, 8]), t on 3 df = 3.1824.
    est = estimate(_counts((2, 2), (1, 2), (0, 2), (1, 2)))
    assert est.method == "cluster-wilson-t"
    assert est.rate == 0.5
    assert est.se == pytest.approx(math.sqrt(0.5 / 12))
    assert est.n_eff == pytest.approx(6.0)
    assert est.n_tasks == 4 and est.n_attempts == 8
    assert round(est.critical, 4) == 3.1824
    low, high = wilson(0.5, 6.0, est.critical)
    assert (est.low, est.high) == pytest.approx((low, high))
    assert est.low == pytest.approx(1.0 - est.high)  # symmetric at p = 0.5


def test_estimate_clamps_the_effective_sample_size() -> None:
    # Same rate on every task: no between-task spread, so n_eff is all attempts.
    same = estimate(_counts((3, 5), (3, 5), (3, 5)))
    assert same.se == 0.0 and same.n_eff == 15.0
    # All pass: n_eff falls back to the number of tasks (the conservative end).
    full = estimate(_counts((4, 4), (4, 4), (4, 4)))
    assert full.rate == 1.0 and full.n_eff == 3.0 and full.high == 1.0
    none = estimate(_counts((0, 4), (0, 4), (0, 4)))
    assert none.rate == 0.0 and none.n_eff == 3.0
    assert none.low == pytest.approx(0.0, abs=1e-12)  # center - half, up to rounding
    # Strong clustering pushes n_eff down to n; it never goes below it.
    clustered = estimate(_counts((10, 10), (0, 10), (10, 10), (0, 10)))
    assert clustered.n_eff == 4.0
    # Weak clustering would push it above N; it never goes above it.
    flat = estimate(_counts((5, 10), (6, 10), (5, 10), (6, 10)))
    assert flat.n_eff == 40.0


def test_estimate_single_task_and_errors() -> None:
    est = estimate([TaskCount("only", 8, 10)])
    assert est.method == "wilson-single-task"
    assert math.isnan(est.se) and est.n_eff == 10.0 and est.n_tasks == 1
    assert (round(est.low, 4), round(est.high, 4)) == (0.4902, 0.9433)
    with pytest.raises(ValueError, match="no tasks"):
        estimate([])


def test_estimate_to_dict() -> None:
    est = estimate(_counts((1, 2), (2, 2)))
    data = est.to_dict()
    assert set(data) == {"rate", "se", "low", "high", "n_tasks", "n_attempts", "n_eff",
                         "critical", "method"}
    assert data["rate"] == 0.75 and data["n_tasks"] == 2 and data["method"] == "cluster-wilson-t"
    assert isinstance(est, Estimate)


def test_estimate_confidence_level_changes_width() -> None:
    counts = _counts((3, 5), (1, 5), (4, 5), (2, 5), (5, 5))
    wide, narrow = estimate(counts, 0.99), estimate(counts, 0.80)
    assert wide.high - wide.low > narrow.high - narrow.low


# Bootstrap ---------------------------------------------------------------------------------

def test_bootstrap_is_deterministic_with_a_seed() -> None:
    counts = _counts((2, 2), (1, 2), (0, 2), (1, 2), (2, 2))
    first = bootstrap_interval(counts, resamples=500, seed=3)
    assert first == bootstrap_interval(counts, resamples=500, seed=3)
    assert 0.0 <= first[0] <= 0.6 <= first[1] <= 1.0


def test_bootstrap_hand_cases() -> None:
    # Every task has the same rate, so every resample has that mean.
    assert bootstrap_interval(_counts((1, 4), (1, 4), (1, 4)), resamples=200) == (0.25, 0.25)
    # Two tasks at 0 and 1: resample means are 0, 0.5 or 1.
    low, high = bootstrap_interval(_counts((0, 1), (1, 1)), resamples=2000, seed=1)
    assert (low, high) == (0.0, 1.0)
    with pytest.raises(ValueError, match="no tasks"):
        bootstrap_interval([])


# mean_interval and paired_difference -------------------------------------------------------

def test_mean_interval_hand_computed() -> None:
    diff = mean_interval([0.2, 0.4, 0.6], clamp=None)
    se = math.sqrt(0.08 / 6)
    assert diff.mean == pytest.approx(0.4) and diff.se == pytest.approx(se)
    assert diff.critical == pytest.approx(4.302653, abs=1e-6)
    assert diff.low == pytest.approx(0.4 - 4.302653 * se, abs=1e-6)
    assert diff.high == pytest.approx(0.4 + 4.302653 * se, abs=1e-6)
    assert diff.n_tasks == 3
    clamped = mean_interval([0.2, 0.4, 0.6])
    assert clamped.low == 0.0 and clamped.high == pytest.approx(diff.high)
    assert mean_interval([0.9, 1.0, 1.0]).high == 1.0
    assert set(diff.to_dict()) == {"mean", "se", "low", "high", "n_tasks", "critical"}


def test_mean_interval_single_value_and_errors() -> None:
    one = mean_interval([0.3])
    assert math.isnan(one.se) and (one.low, one.high) == (0.0, 1.0)
    unclamped = mean_interval([0.3], clamp=None)
    assert unclamped.low == -math.inf and unclamped.high == math.inf
    with pytest.raises(ValueError, match="no values"):
        mean_interval([])


def test_paired_difference_uses_shared_tasks_only() -> None:
    base = [TaskCount("a", 4, 4), TaskCount("b", 2, 4), TaskCount("c", 0, 4),
            TaskCount("only-base", 4, 4)]
    cand = [TaskCount("a", 3, 4), TaskCount("b", 2, 4), TaskCount("c", 1, 4),
            TaskCount("only-cand", 0, 4)]
    diff = paired_difference(cand, base)
    assert isinstance(diff, Difference)
    assert diff.n_tasks == 3
    assert diff.mean == pytest.approx(0.0)
    # d = (-0.25, 0, 0.25): SE = sqrt(0.125 / 6), t on 2 df.
    assert diff.se == pytest.approx(math.sqrt(0.125 / 6))
    assert diff.low < -0.25  # not clamped to [0, 1]
    with pytest.raises(ValueError, match="at least two shared tasks"):
        paired_difference([TaskCount("a", 1, 2)], [TaskCount("a", 2, 2), TaskCount("b", 0, 2)])


def test_minimum_detectable_effect() -> None:
    expected = 0.02 + (critical_value(40) + Z80) * 0.05
    assert minimum_detectable_effect(0.05, 40, 0.02) == pytest.approx(expected)
    assert minimum_detectable_effect(0.0, 40, 0.03) == pytest.approx(0.03)
    higher_power = minimum_detectable_effect(0.05, 40, 0.02, power=0.95)
    assert higher_power > minimum_detectable_effect(0.05, 40, 0.02)


# pass@k and pass^k -------------------------------------------------------------------------

def _chen(n: int, c: int, k: int) -> float:
    return 1.0 - math.comb(n - c, k) / math.comb(n, k)


@pytest.mark.parametrize(("c", "n", "k"), [(3, 10, 1), (3, 10, 2), (3, 10, 5), (0, 5, 3),
                                           (5, 5, 1), (1, 10, 10), (7, 10, 4), (2, 3, 2)])
def test_pass_at_k_matches_chen_et_al(c: int, n: int, k: int) -> None:
    value = pass_at_k_task(c, n, k)
    if n - c < k:
        assert value == 1.0
    else:
        assert value == pytest.approx(_chen(n, c, k))


def test_pass_at_k_hand_values_and_errors() -> None:
    assert pass_at_k_task(3, 10, 2) == pytest.approx(24 / 45)
    assert pass_at_k_task(3, 10, 1) == pytest.approx(0.3)
    assert pass_at_k_task(3, 10, 8) == 1.0
    assert pass_hat_k_task(3, 10, 2) == pytest.approx(3 / 45)
    assert pass_hat_k_task(3, 10, 1) == pytest.approx(0.3)
    assert pass_hat_k_task(3, 10, 4) == 0.0
    assert pass_hat_k_task(10, 10, 10) == 1.0
    with pytest.raises(ValueError, match="k cannot exceed"):
        pass_at_k_task(1, 3, 4)
    with pytest.raises(ValueError, match="k cannot exceed"):
        pass_hat_k_task(1, 3, 4)


def test_pass_at_k_and_hat_k_over_tasks() -> None:
    counts = _counts((4, 4), (2, 4), (0, 4))
    at2 = pass_at_k(counts, 2)
    assert at2.mean == pytest.approx((1.0 + (1 - 1 / 6) + 0.0) / 3)
    hat2 = pass_hat_k(counts, 2)
    assert hat2.mean == pytest.approx((1.0 + 1 / 6 + 0.0) / 3)
    assert hat2.n_tasks == 3 and 0.0 <= hat2.low <= hat2.mean <= hat2.high <= 1.0
    # k = 1 is the plain pass rate for both.
    assert pass_at_k(counts, 1).mean == pytest.approx(0.5)
    assert pass_hat_k(counts, 1).mean == pytest.approx(0.5)


@settings(max_examples=60, deadline=None)
@given(st.integers(1, 7).flatmap(lambda n: st.tuples(st.just(n), st.integers(0, n),
                                                     st.integers(1, n))))
def test_pass_at_k_and_hat_k_by_enumeration(case: tuple[int, int, int]) -> None:
    """pass@k: some draw of k without replacement passes; pass^k: every draw passes."""
    n, c, k = case
    outcomes = [True] * c + [False] * (n - c)
    subsets = list(itertools.combinations(outcomes, k))
    any_pass = sum(any(s) for s in subsets) / len(subsets)
    all_pass = sum(all(s) for s in subsets) / len(subsets)
    assert pass_at_k_task(c, n, k) == pytest.approx(any_pass)
    assert pass_hat_k_task(c, n, k) == pytest.approx(all_pass)


# percentile --------------------------------------------------------------------------------

def test_percentile_on_a_0_to_100_scale() -> None:
    data = [4.0, 1.0, 3.0, 2.0]
    assert percentile(data, 0) == 1.0
    assert percentile(data, 50) == 2.5
    assert percentile(data, 25) == 1.75
    assert percentile(data, 100) == 4.0
    assert percentile(range(1, 101), 95) == pytest.approx(95.05)
    assert percentile([7.0], 95) == 7.0
    assert math.isnan(percentile([], 50))
    assert percentile(iter([3.0, 1.0, 2.0]), 50) == 2.0


# Properties --------------------------------------------------------------------------------

_task = st.integers(1, 8).flatmap(lambda k: st.tuples(st.integers(0, k), st.just(k)))
_tasks = st.lists(_task, min_size=1, max_size=25)


@settings(max_examples=80, deadline=None)
@given(_tasks)
def test_interval_contains_estimate_and_stays_in_unit_range(pairs: list[tuple[int, int]]) -> None:
    est = estimate(_counts(*pairs))
    assert 0.0 <= est.low <= est.rate + 1e-12
    assert est.rate - 1e-12 <= est.high <= 1.0
    assert est.n_tasks <= est.n_eff <= est.n_attempts


@settings(max_examples=80, deadline=None)
@given(st.lists(_task, min_size=2, max_size=20), st.integers(2, 4))
def test_interval_is_wider_with_fewer_tasks(pairs: list[tuple[int, int]], copies: int) -> None:
    few = estimate(_counts(*pairs))
    many = estimate(_counts(*(pairs * copies)))
    assert many.rate == pytest.approx(few.rate)
    assert many.high - many.low <= few.high - few.low + 1e-12


@settings(max_examples=60, deadline=None)
@given(_tasks, st.integers(0, 2**16))
def test_bootstrap_stays_within_task_rates(pairs: list[tuple[int, int]], seed: int) -> None:
    counts = _counts(*pairs)
    low, high = bootstrap_interval(counts, resamples=50, seed=seed)
    rates = [c.rate for c in counts]
    assert min(rates) - 1e-12 <= low <= high <= max(rates) + 1e-12


@settings(max_examples=60, deadline=None)
@given(st.floats(0.0, 1.0), st.floats(1.0, 500.0), st.floats(0.5, 4.0))
def test_wilson_contains_p_and_stays_in_unit_range(p: float, n: float, z: float) -> None:
    low, high = wilson(p, n, z)
    assert 0.0 <= low <= p + 1e-9 and p - 1e-9 <= high <= 1.0
