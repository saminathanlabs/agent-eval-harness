# Statistics: methods and evidence

| Field | Value |
|---|---|
| Status | v1, matches the code at `src/agent_eval_harness/stats.py`, `gate.py`, `agreement.py`, `simulate.py` |
| Evidence | [evidence/demo/simulation.json](../evidence/demo/simulation.json), [evidence/demo/fixtures/report.md](../evidence/demo/fixtures/report.md) |
| Reproduce | `agent-eval simulate --out sim.json --reps 1000` (seeded, about 20 seconds) |

This page says how every number in a report is computed, and shows by simulation that the method does what it claims. Nothing here is assumed: each claim below has a seeded simulation or a test behind it.

## 1. Why attempts are not independent

A run has n tasks and k attempts per task. Attempts of the same task share the task's difficulty, so they are correlated. Treating all n·k attempts as independent coin flips makes the interval too narrow. The simulation in section 5 shows a naive Wilson interval over all attempts covering the truth only 84% to 90% of the time when it claims 95%. The fix is to treat the task as the unit (a cluster), as recommended by Miller (2024).

## 2. Pass rate and its interval

Notation: task i has c_i passes in k_i attempts, p_i = c_i / k_i, n tasks, N = Σ k_i attempts.

1. **Estimate.** p̂ = (1/n) Σ p_i. Every task has equal weight.
2. **Clustered standard error.** SE = √( Σ (p_i − p̂)² / (n(n − 1)) ). This is the standard error of a mean of task-level rates, and equals the clustered estimator in Miller (2024) when every k_i is the same.
3. **Critical value.** t = t(0.975, n − 1), the Student t quantile, not 1.96, because many categories have few tasks. The t quantile is computed in-house from the regularized incomplete beta function and tested against tabulated values.
4. **Effective sample size (design effect).** n_eff = clamp( p̂(1 − p̂) / SE², n, N ). If tasks were all equally hard, n_eff would be close to N; if outcomes depended only on the task, n_eff would be n.
5. **Interval.** The Wilson score interval (Wilson 1927) at (p̂, n_eff) with critical value t. Wilson keeps the interval inside [0, 1] and behaves well near 0 and 1, where a plain p̂ ± t·SE interval collapses to zero width.
6. **Edge cases.** When p̂ is 0 or 1 the SE is 0, so n_eff is set to n (never N): a perfect score on 10 tasks is not treated like a perfect score on 50 independent trials. With one task the interval falls back to plain Wilson over its attempts and is labeled `wilson-single-task`.
7. **Check.** A 2,000-resample percentile bootstrap over tasks is reported beside every τ-bench estimate. On the four τ-bench runs the two agree to within about one point (for example gpt-4o airline: clustered 32.1% to 52.6%, bootstrap 31.0% to 52.5%).

## 3. Comparing two configurations

1. **Paired difference.** On the tasks both configurations ran, d_i = p_i(candidate) − p_i(baseline). The difference is mean(d), with SE_d = clustered SE of the d_i and the t interval mean(d) ± t·SE_d.
2. **Common random numbers.** Each attempt gets a seed from sha256(base seed, suite, task, attempt). The configuration name is not part of it, so every configuration sees the same tool faults and, for the fixture agents, the same random draws. This is the classic variance-reduction technique from simulation: shared randomness cancels in the difference. For a live API it removes only the harness's own noise, because the model's sampling is not seeded.
3. **Real example.** Claude 3.5 Sonnet minus gpt-4o on τ-bench retail, 115 shared tasks: +8.8 points (95% CI +2.5 to +15.1). On airline, 50 shared tasks: +4.0 points (−5.7 to +13.7), which does not exclude zero.

## 4. Capability and reliability

1. **pass@k**, the chance that at least one of k tries succeeds, uses the unbiased estimator of Chen et al. (2021): per task 1 − C(k_i − c_i, k) / C(k_i, k), averaged over tasks, with a clustered t interval.
2. **pass^k**, the chance that all k tries succeed, follows Yao et al. (2024): per task C(c_i, k) / C(k_i, k), averaged over tasks. It is the reliability number a user feels.
3. Both need k ≤ k_i. Compare models at the same k: τ-bench ran gpt-4o 4 times and Sonnet 8 times per task, so the report's default pass^k uses different k for the two models. At k = 4 for both, retail pass^4 is 38.3% for gpt-4o and 46.2% for Sonnet.

## 5. Does the interval cover the truth? (simulation)

Each cell draws task rates from a beta distribution with the given mean and concentration 4 (the same model the fixture agents use), runs 5 attempts per task, and repeats 1,000 times with a fixed seed. Truth is the mean of the beta distribution.

| Tasks | True rate | Clustered interval coverage | Naive Wilson coverage | Mean width |
|---|---|---|---|---|
| 5 | 0.02 | 96.8% | 87.7% | 0.536 |
| 5 | 0.50 | 98.7% | 86.9% | 0.584 |
| 5 | 0.98 | 97.3% | 86.6% | 0.539 |
| 20 | 0.02 | 97.5% | 89.6% | 0.118 |
| 20 | 0.50 | 95.8% | 84.1% | 0.268 |
| 20 | 0.98 | 96.3% | 87.3% | 0.117 |
| 80 | 0.02 | 92.4% | 86.9% | 0.039 |
| 80 | 0.50 | 95.5% | 85.2% | 0.132 |
| 80 | 0.98 | 92.4% | 86.4% | 0.039 |

What this shows:

1. The clustered interval is close to 95% across the grid. It is conservative with 5 tasks (wide, as it should be) and about 2.6 points under nominal at extreme rates with 80 tasks, where most tasks have zero (or all) passes and the task-rate distribution is very skewed.
2. The naive interval undercovers everywhere, by 5 to 11 points. This is the error a one-run, count-all-attempts eval makes.
3. With 5 tasks the honest interval is more than 50 points wide. Small evals cannot support fine comparisons, and the harness says so instead of hiding it.

Two more checks:

1. **100 simulated runs** of 76 tasks at a true rate of 0.70: the interval contains the truth in 96 of 100 runs (mean width 12.4 points). The dashboard's hero scene draws these 100 intervals.
2. **End-to-end through the real loop.** 30 runs of the full harness (agent loop, tools, faults, checkers) with fresh planted task rates each run, 76 tasks × 5 attempts: the interval contains the mean planted rate of that run's tasks in 30 of 30 runs. This is expected to be above 95%, because the interval also allows for which tasks were drawn, while this target holds the tasks fixed. It confirms that the loop and checkers add no bias, not that coverage is exactly nominal.
3. **The demo run.** All 6 configuration × suite intervals in the demo contain their planted rate ([report](../evidence/demo/fixtures/report.md)).

## 6. The regression gate

### Rule

For each suite, block (exit 1) if and only if

  mean(d) + t·SE_d < −τ, with τ = 0.02 by default,

that is, when the whole 95% interval of the paired difference lies below minus the tolerance. The run is blocked if any suite blocks. An optional `non_inferiority` mode is stricter: it blocks unless mean(d) − t·SE_d > −τ, so the candidate must show it is not worse. Cost per attempt and p95 latency ceilings are separate, absolute checks.

### Contract (exit 2, never a silent pass)

The gate exits 2 when suite hashes differ between baseline and candidate, when the scheduled attempts per task differ, when completion (graded attempts over scheduled attempts) is below 95%, when fewer than 2 tasks are shared, when a file is missing or malformed, or when a schema version is unknown. One errored attempt does not change the design: the check compares the scheduled k (the maximum attempts on any task), and the completion floor catches real losses.

### Minimum detectable effect

The gate prints the drop it can catch with 80% power:

  MDE = τ + (t + 0.84)·SE_d.

In the demo the no-op comparison (different seed, so no shared randomness) has an MDE of 11.6 points on BFCL and 12.2 on ops; the planted-regression comparison (shared seeds) has 6.9 and 7.8. A gate that cannot see a 5-point drop should say so, and this one does on every run.

### Power and false blocks (simulation)

40 tasks, 5 attempts, mean rate 0.80, tolerance 0.02, 1,000 repetitions per row.

| True drop | Block rate, shared seeds | Mean MDE | Block rate, independent seeds | Mean MDE |
|---|---|---|---|---|
| 0.00 | 0.0% | 0.020 | 1.1% | 0.121 |
| 0.02 | 0.4% | 0.047 | 3.3% | 0.123 |
| 0.05 | 42.4% | 0.064 | 11.5% | 0.128 |
| 0.08 | 91.5% | 0.074 | 33.0% | 0.130 |
| 0.10 | 98.6% | 0.080 | 50.3% | 0.132 |
| 0.15 | 100.0% | 0.092 | 89.3% | 0.134 |

How to read it:

1. **False blocks.** With independent seeds and no change, the gate blocks 1.1% of the time per suite (about 2% for the two-suite demo). The 0.0% with shared seeds is true by construction: with no change and the same random draws the two runs are identical, so it is not evidence of anything. The independent-seeds row is the honest false-block rate, and it is close to a live API, where the model's own sampling is not shared.
2. **Power.** Shared randomness roughly doubles the power at moderate drops: a true 5-point drop is caught 42% of the time with shared seeds and 12% without. A 10-point drop is caught 99% and 50% of the time.
3. **Live models.** For a live model only the harness noise is shared, so expect power between the two columns, nearer the independent one. Raise attempts or tasks to lower the MDE.

### Demo results

| Change | Suite | Difference (95% CI) | MDE | Decision |
|---|---|---|---|---|
| No-op, new seed | bfcl | +5.0 (−1.8 to +11.8) | 11.6 | pass |
| No-op, new seed | ops | +1.1 (−6.1 to +8.3) | 12.2 | pass |
| Planted 10-point drop, same seed | bfcl | −8.0 (−11.5 to −4.5) | 6.9 | block |
| Planted 10-point drop, same seed | ops | −10.6 (−14.7 to −6.4) | 7.8 | block |

Decisions: [gate-noop.decision.json](../evidence/demo/gate-noop.decision.json), [gate-regressed.decision.json](../evidence/demo/gate-regressed.decision.json). CI reruns both on every push and fails unless the no-op passes and the regression blocks.

## 7. Judge agreement

1. **Cohen's kappa** (Cohen 1960): κ = (p_o − p_e) / (1 − p_e), with p_o the observed agreement and p_e the agreement expected from each rater's label frequencies. It is undefined when p_e = 1 (both raters always give the same single label), and the harness reports it as undefined rather than as 0 or 1.
2. **Beside kappa**: raw agreement and, for pass or fail labels, positive and negative agreement, because kappa can be low when one label is rare even if raw agreement is high.
3. **Interval**: a 2,000-resample percentile bootstrap over items.
4. **Bar**: calibration passes when κ ≥ 0.6 on at least 100 items, the lower edge of "substantial" in Landis and Koch (1977). The CI is published next to the bar, so a judge that passes on the point estimate but not on the lower bound is visible.
5. **Validation on public human labels.** PandaLM's test set (Wang et al. 2023) has 999 items labeled by 3 annotators with three classes (response 1 better, response 2 better, tie). The harness reproduces the published inter-annotator kappas (0.852, 0.879, 0.862 against 0.85, 0.88, 0.86 in the PandaLM README) and finds that both recorded LLM judges fail the bar against the human majority: GPT-3.5 at 0.476 (0.429 to 0.520) and PandaLM-7B at 0.435 (0.390 to 0.482).
6. **Limit.** PandaLM is a three-way preference task, not pass or fail on these suites. The result validates the method, not an in-domain judge. The labeling sample for in-domain labels is stratified half machine-pass, half machine-fail, which changes the label balance compared with a random sample; kappa on that sample measures agreement on a balanced set and is reported as such. The bootstrap resamples items with no stratum reweighting. See [LABELING.md](LABELING.md).
7. **Limit of the human baseline.** The PandaLM authors removed items on which the annotators diverged a lot (about 2.5K items down to about 1K) so that each annotator's agreement stays near 0.85. The human kappas are therefore on an easier, filtered set, and a judge measured on the same set is measured on that set too.

## 8. Multiplicity

The gate has one primary metric per suite. Per-category intervals in the report are descriptive and are not adjusted for multiple comparisons. With 7 categories in the ops suite, one category interval excluding a value by chance is not surprising; do not act on a single category without a planned follow-up run.

## 9. References

1. Miller, E. (2024). Adding Error Bars to Evals: A Statistical Approach to Language Model Evaluations. arXiv:2411.00640.
2. Chen, M., et al. (2021). Evaluating Large Language Models Trained on Code. arXiv:2107.03374.
3. Yao, S., Shinn, N., Razavi, P., and Narasimhan, K. (2024). τ-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains. arXiv:2406.12045.
4. Wilson, E. B. (1927). Probable inference, the law of succession, and statistical inference. Journal of the American Statistical Association, 22(158), 209 to 212.
5. Cohen, J. (1960). A coefficient of agreement for nominal scales. Educational and Psychological Measurement, 20(1), 37 to 46.
6. Landis, J. R., and Koch, G. G. (1977). The measurement of observer agreement for categorical data. Biometrics, 33(1), 159 to 174.
7. Wang, Y., et al. (2023). PandaLM: An Automatic Evaluation Benchmark for LLM Instruction Tuning Optimization. arXiv:2306.05087.
8. Kish, L. (1965). Survey Sampling. Wiley. (Design effect and effective sample size.)

Verification of each source (link, date checked, what was checked) is recorded in [AUDIT.md](../AUDIT.md#sources).
