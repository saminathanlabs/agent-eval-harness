"""Statistics for repeated-attempt agent evaluations.

Notation: task i has c_i passes in k_i attempts, p_i = c_i / k_i, n tasks and
N = sum k_i attempts. Attempts of one task are correlated, so the task is the
unit of analysis (Miller 2024, "Adding Error Bars to Evals", arXiv:2411.00640).

* ``estimate``: p_hat = mean(p_i); clustered SE over task means; Wilson score
  interval at the effective sample size n_eff = clamp(p(1-p)/SE^2, n, N) with a
  Student t critical value on n-1 degrees of freedom.
* ``bootstrap_interval``: task-level percentile bootstrap, reported as a check.
* ``paired_difference``: d_i = p_i(candidate) - p_i(baseline) on shared tasks.
* ``pass_at_k``: unbiased estimator of Chen et al. 2021 (arXiv:2107.03374).
* ``pass_hat_k``: pass^k of Yao et al. 2024 (tau-bench, arXiv:2406.12045).

Everything is standard library only and tested against hand-computed values.
"""

from __future__ import annotations

import math
import random
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from statistics import NormalDist

Z80 = NormalDist().inv_cdf(0.80)


@dataclass(frozen=True)
class TaskCount:
    task_id: str
    passes: int
    attempts: int

    def __post_init__(self) -> None:
        if self.attempts <= 0 or not 0 <= self.passes <= self.attempts:
            raise ValueError(f"invalid count for {self.task_id}: {self.passes}/{self.attempts}")

    @property
    def rate(self) -> float:
        return self.passes / self.attempts


@dataclass(frozen=True)
class Estimate:
    rate: float
    se: float
    low: float
    high: float
    n_tasks: int
    n_attempts: int
    n_eff: float
    critical: float
    method: str

    def to_dict(self) -> dict[str, float | int | str]:
        return {
            "rate": self.rate,
            "se": self.se,
            "low": self.low,
            "high": self.high,
            "n_tasks": self.n_tasks,
            "n_attempts": self.n_attempts,
            "n_eff": self.n_eff,
            "critical": self.critical,
            "method": self.method,
        }


@dataclass(frozen=True)
class Difference:
    mean: float
    se: float
    low: float
    high: float
    n_tasks: int
    critical: float

    def to_dict(self) -> dict[str, float | int]:
        return {
            "mean": self.mean,
            "se": self.se,
            "low": self.low,
            "high": self.high,
            "n_tasks": self.n_tasks,
            "critical": self.critical,
        }


# Student t quantile -----------------------------------------------------------------


def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for the regularized incomplete beta (Numerical Recipes 6.4)."""
    tiny = 1e-300
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 400):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c if abs(1.0 + aa / c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c if abs(1.0 + aa / c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 3e-14:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    """Regularized incomplete beta I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    ln_front = (
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)
    )
    front = math.exp(ln_front)
    if x < (a + 1.0) / (a + b + 2.0):
        return front * _betacf(a, b, x) / a
    return 1.0 - front * _betacf(b, a, 1.0 - x) / b


def t_cdf(t: float, df: float) -> float:
    if df <= 0:
        raise ValueError("degrees of freedom must be positive")
    x = df / (df + t * t)
    tail = 0.5 * betainc(df / 2.0, 0.5, x)
    return 1.0 - tail if t >= 0 else tail


def t_ppf(p: float, df: float) -> float:
    """Quantile of Student's t distribution by bisection on the CDF."""
    if not 0.0 < p < 1.0:
        raise ValueError("p must be in (0, 1)")
    if p == 0.5:
        return 0.0
    if p < 0.5:
        return -t_ppf(1.0 - p, df)
    lo, hi = 0.0, 1.0
    while t_cdf(hi, df) < p:
        hi *= 2.0
        if hi > 1e8:
            return math.inf
    for _ in range(200):
        mid = (lo + hi) / 2.0
        if t_cdf(mid, df) < p:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-12:
            break
    return (lo + hi) / 2.0


def critical_value(n_tasks: int, confidence: float = 0.95) -> float:
    """Two-sided t critical value on n-1 degrees of freedom; normal when n is large."""
    q = 0.5 + confidence / 2.0
    if n_tasks < 2:
        return NormalDist().inv_cdf(q)
    return t_ppf(q, n_tasks - 1)


# Interval estimates ---------------------------------------------------------------


def wilson(p: float, n: float, critical: float) -> tuple[float, float]:
    """Wilson score interval for proportion p at sample size n."""
    if n <= 0:
        return (0.0, 1.0)
    c2 = critical * critical
    denom = 1.0 + c2 / n
    center = (p + c2 / (2.0 * n)) / denom
    half = critical / denom * math.sqrt(max(p * (1.0 - p) / n + c2 / (4.0 * n * n), 0.0))
    return (max(0.0, center - half), min(1.0, center + half))


def clustered_se(rates: Sequence[float]) -> float:
    """SE of the mean of per-task rates: sqrt(sum (p_i - p)^2 / (n (n - 1)))."""
    n = len(rates)
    if n < 2:
        return math.nan
    mean = sum(rates) / n
    return math.sqrt(sum((r - mean) ** 2 for r in rates) / (n * (n - 1)))


def estimate(counts: Sequence[TaskCount], confidence: float = 0.95) -> Estimate:
    """Pass rate with a task-clustered, design-effect Wilson interval."""
    if not counts:
        raise ValueError("no tasks to estimate")
    n = len(counts)
    big_n = sum(c.attempts for c in counts)
    rates = [c.rate for c in counts]
    p = sum(rates) / n
    if n == 1:
        crit = NormalDist().inv_cdf(0.5 + confidence / 2.0)
        low, high = wilson(p, big_n, crit)
        return Estimate(p, math.nan, low, high, 1, big_n, float(big_n), crit, "wilson-single-task")
    se = clustered_se(rates)
    crit = critical_value(n, confidence)
    if p in (0.0, 1.0):
        n_eff = float(n)
    elif se == 0.0:
        n_eff = float(big_n)
    else:
        n_eff = min(max(p * (1.0 - p) / (se * se), float(n)), float(big_n))
    low, high = wilson(p, n_eff, crit)
    return Estimate(p, se, low, high, n, big_n, n_eff, crit, "cluster-wilson-t")


def bootstrap_interval(
    counts: Sequence[TaskCount], resamples: int = 2000, seed: int = 0, confidence: float = 0.95
) -> tuple[float, float]:
    """Percentile bootstrap over tasks (clusters)."""
    if not counts:
        raise ValueError("no tasks")
    rng = random.Random(seed)  # noqa: S311 - statistics, not security
    rates = [c.rate for c in counts]
    n = len(rates)
    means = sorted(sum(rng.choice(rates) for _ in range(n)) / n for _ in range(resamples))
    alpha = (1.0 - confidence) / 2.0
    lo_i = max(0, math.floor(alpha * resamples))
    hi_i = min(resamples - 1, math.ceil((1.0 - alpha) * resamples) - 1)
    return (means[lo_i], means[hi_i])


def mean_interval(
    values: Sequence[float],
    confidence: float = 0.95,
    clamp: tuple[float, float] | None = (0.0, 1.0),
) -> Difference:
    """Mean of per-task values with a clustered t interval."""
    n = len(values)
    if n == 0:
        raise ValueError("no values")
    mean = sum(values) / n
    se = clustered_se(values) if n > 1 else math.nan
    crit = critical_value(n, confidence)
    if math.isnan(se):
        low, high = (-math.inf, math.inf)
    else:
        low, high = mean - crit * se, mean + crit * se
    if clamp is not None:
        low, high = max(clamp[0], low), min(clamp[1], high)
    return Difference(mean, se, low, high, n, crit)


def paired_difference(
    candidate: Sequence[TaskCount], baseline: Sequence[TaskCount], confidence: float = 0.95
) -> Difference:
    """Candidate minus baseline over the tasks both contain."""
    base = {c.task_id: c for c in baseline}
    diffs = [c.rate - base[c.task_id].rate for c in candidate if c.task_id in base]
    if len(diffs) < 2:
        raise ValueError("need at least two shared tasks for a paired comparison")
    return mean_interval(diffs, confidence, clamp=None)


def minimum_detectable_effect(
    se_diff: float, n_tasks: int, tolerance: float, confidence: float = 0.95, power: float = 0.80
) -> float:
    """Smallest true drop the gate catches with the given power: tau + (t + z_power) * SE_d."""
    z_power = NormalDist().inv_cdf(power)
    return tolerance + (critical_value(n_tasks, confidence) + z_power) * se_diff


def pass_at_k_task(c: int, n: int, k: int) -> float:
    """Unbiased pass@k for one task (Chen et al. 2021): 1 - C(n-c, k) / C(n, k)."""
    if k > n:
        raise ValueError("k cannot exceed attempts")
    if n - c < k:
        return 1.0
    return 1.0 - math.comb(n - c, k) / math.comb(n, k)


def pass_hat_k_task(c: int, n: int, k: int) -> float:
    """pass^k for one task (Yao et al. 2024): C(c, k) / C(n, k)."""
    if k > n:
        raise ValueError("k cannot exceed attempts")
    return math.comb(c, k) / math.comb(n, k)


def pass_at_k(counts: Sequence[TaskCount], k: int) -> Difference:
    return mean_interval([pass_at_k_task(c.passes, c.attempts, k) for c in counts])


def pass_hat_k(counts: Sequence[TaskCount], k: int) -> Difference:
    return mean_interval([pass_hat_k_task(c.passes, c.attempts, k) for c in counts])


def percentile(values: Iterable[float], q: float) -> float:
    """Linear-interpolated percentile, q in [0, 100]."""
    data = sorted(values)
    if not data:
        return math.nan
    if len(data) == 1:
        return data[0]
    pos = (len(data) - 1) * q / 100.0
    lo = math.floor(pos)
    hi = min(lo + 1, len(data) - 1)
    return data[lo] + (data[hi] - data[lo]) * (pos - lo)
