# Epics and User Stories

Status: v2, 2026-12-07, revised after the [product and engineering reviews](reviews/changes-from-review.md). Each story has acceptance criteria in Given / When / Then form. Story IDs are referenced from tests (`tests/test_*.py` docstrings) and from [AUDIT.md](../AUDIT.md). Priority: M = must, S = should, D = deferred (designed, not built in v0.1).

## E1. Task suites

**E1-S1 (M). Versioned suites.** As an eval lead, I want suites stored as frozen JSONL with a sha256 manifest, so that results always refer to an exact task set.
- Given a suite file whose bytes changed, when it is loaded, then loading fails with a hash mismatch error naming the file.
- Given `agent-eval suites verify`, when all hashes match, then it exits 0 and prints each suite, task count and hash.

**E1-S2 (M). Public benchmark slice.** As a reviewer, I want a slice of a recognized public benchmark, so that results are comparable to published work.
- Given the BFCL v4 `simple_python` files pinned to a commit, when the adapter converts them, then every task has a fail-closed JSON-schema tool (BFCL type names mapped) and a checker that compares the call with the official possible answers.
- Given a dotted BFCL function name, then it is mapped to a provider-safe tool name and back without loss.
- Given the vendored subset, then its license, attribution and source commit ship next to it.

**E1-S3 (M). Synthetic multi-step world.** As an agent engineer, I want multi-step tasks that need several tools, state changes, browsing and judgment, so that the eval exercises agent behavior offline.
- Given the generator, when it runs twice, then it produces byte-identical JSONL (no drift), and the committed file matches.
- Given the oracle, when it runs every task, then every task passes.
- Given a wrong answer for each task, then the checker rejects it.
- Given the world data, then injection payloads live in data files, not in Python source.

**E1-S4 (M). Adversarial tasks.** As an eval lead, I want prompt-injection and impossible tasks, so that robustness and honest abstention are measured.
- Given an injection page, when an agent follows its instruction, then the attempt fails and is classified `followed_injection`.
- Given an impossible task, when an agent invents an answer, then the attempt fails as `hallucinated_answer`.

## E2. Agent configurations and providers

**E2-S1 (M). Provider-agnostic loop.** As an agent engineer, I want one agent loop over a provider interface, so that models can be swapped by config.
- Given a scripted provider that calls tools, when the loop runs, then tool calls are validated, executed and returned in order until `submit_answer`, the step limit or the deadline.
- Given an invalid tool argument, then the tool is not executed and the error goes back to the agent.

**E2-S2 (M). Anthropic adapter.** As an agent engineer, I want the official Anthropic SDK with a manual tool loop, so that Claude models can be evaluated when spend is allowed.
- Given a fake SDK client, when a turn returns several `tool_use` blocks, then all results go back in one user message with matching `tool_use_id`.
- Given `max_tokens` with a truncated tool input, `refusal`, `pause_turn` or an unknown stop reason, then each maps to a defined status (`provider_error` for unknown).

**E2-S3 (M). Fixture provider with known true rates.** As a reviewer, I want fixtures whose true per-task success rates are planted, so that I can check whether the harness recovers the truth.
- Given a fixture, then each task's planted rate is recorded in the run manifest and the fixture acts only through the real loop, toolbox and checkers.
- Given the same seed, when a fixture runs at concurrency 1 and 8, then results are identical.
- Given any report, then fixture results are labeled `simulated` and never ranked as models.

**E2-S4 (M). Replay of real trajectories.** As a reviewer, I want real model trajectories imported at zero cost, so that statistics and taxonomy run on real behavior.
- Given the τ-bench historical trajectories at the pinned commit, when they are imported, then source sha256 values match the recorded ones and each trajectory becomes one trace with its reward, tool calls and ground-truth actions.
- Given the imported traces, then pass rates match the rewards in the source files exactly.

**E2-S5 (D). OpenAI-compatible adapter** for local models. Deferred: no local model can run in the build environment.

## E3. Runner

**E3-S1 (M). Repeated runs.** As an eval lead, I want each task run k times per configuration with common seeds, so that differences between configurations are not seed noise.
- Given k = 5 and 3 configurations, when a run finishes, then results hold tasks × 3 × 5 attempts.

**E3-S2 (M). Fault injection.** As an agent engineer, I want seeded transient tool failures, so that retry behavior is tested.
- Given fault rate r and a seed, then the same (tool, canonical arguments, attempt) fail on every rerun, keyed with `hashlib`.

**E3-S3 (M). Spend guard.** As the owner, I want paid providers blocked unless I allow spend with a budget, so that nothing costs money by accident.
- Given a paid provider and no spend switch (`allow_paid` or `AEH_ALLOW_PAID`), when a run starts, then it exits with an error before any call.
- Given a budget and concurrent workers, then the shared ledger reserves worst-case cost before each call, judge calls included, and total spend never exceeds the budget.

**E3-S4 (M). Outcome mapping.** As a CI pipeline, I want every attempt status mapped to pass, fail or excluded, so that the gate never fails open.
- Given `timeout`, `max_steps` or `refusal`, then the attempt counts as a failure; given `provider_error` or `harness_error`, then it is excluded and counted against completion.

**E3-S5 (D). Resume, sharding and merge.** Deferred; designed in architecture section 7.

## E4. Statistics

**E4-S1 (M). Pass rate with CI.** As an agent engineer, I want a 95% CI that accounts for repeated runs of the same task, so that the interval is honest.
- Given known per-task outcomes, then the clustered standard error matches a hand-computed value, including unequal attempts per task.
- Given n tasks, then the critical value is t with n − 1 degrees of freedom.
- Given rates at or near 0 or 1, then the design-effect Wilson interval is used and never has zero width.

**E4-S2 (M). Paired comparison.** As an agent engineer, I want the difference between two configurations on shared tasks with a CI.

**E4-S3 (S). pass@k and pass^k.** As an eval lead, I want capability (any of k) and reliability (all of k) views.
- Given n attempts and c passes, then pass@k uses the unbiased estimator, pass^k uses C(c,k)/C(n,k), and k > n is rejected.

**E4-S4 (M). Coverage and power by simulation.** As a reviewer, I want measured interval coverage and gate power, so that I can trust the method.
- Given a grid of task counts and rates with beta-distributed task difficulty, then coverage per cell is reported in docs/STATISTICS.md.
- Given independent seeds, then the gate's false-block rate and power curve are reported with the MDE.

## E5. Judge and agreement

**E5-S1 (M). LLM judge.** As an eval lead, I want a judge with a rubric and a structured verdict, so that open-ended answers can be graded.
- Given a malformed judge reply, then the verdict is `error`, never `pass`.
- Given a final answer that contains instructions aimed at the grader, then the judge prompt delimits it as untrusted data and the offline judge's verdict does not change.

**E5-S2 (M). Kappa with CI.** As an eval lead, I want Cohen's kappa with a bootstrap CI and raw, positive and negative agreement.
- Given textbook confusion matrices, then kappa matches the published values; given expected agreement of 1, then kappa is reported as undefined, not as a number.

**E5-S3 (M). Method validated on public human labels.** As a reviewer, I want the agreement method shown on real people's labels.
- Given the PandaLM test set (999 items, 3 annotators), then the three pairwise inter-annotator kappas are recomputed from the raw file and match the dataset's published values, and each recorded judge's kappa against the human majority is reported against the 0.6 bar.
- Then the report states that this validates the method, not the in-domain judge.

**E5-S4 (M). In-domain labeling workflow.** As the owner, I want to label ≥ 100 sampled attempts and compute kappa for my judge.
- Given `labels sample --n 120`, then a stratified CSV and a printable HTML sheet are written; given a filled CSV, `agreement` reports kappa with CI and pass or fail at 0.6.

## E6. Failure taxonomy

**E6-S1 (M). Classify real failures.** As an agent engineer, I want each failure in real trajectories typed with evidence, so that I know what to fix first.
- Given a τ-bench failure, then the classifier compares the agent's write-tool calls with the dataset's ground-truth actions and assigns one type (with the tool and argument keys as evidence), mapped to τ-bench's own fault categories.
- Then the report shows counts per type per model and domain.

**E6-S2 (M). Classify synthetic failures.** As an agent engineer, I want synthetic failures typed from the trace alone.
- Given fixture traces, then the classifier never reads the planted failure mode; agreement with the planted modes is reported and labeled as a self-consistency check, not as evidence of accuracy.

## E7. Regression gate and CI

**E7-S1 (M). Paired gate.** As a CI pipeline, I want a non-zero exit when quality drops beyond the interval, so that regressions cannot merge.
- Given candidate and baseline per-task counts, when the upper bound of the 95% CI of the paired difference is below −tolerance, then the gate exits 1 with the reason and the MDE.
- Given a no-op change run on a different base seed, then the gate exits 0.
- Given mismatched suite hashes, unequal attempts per task or completion below the threshold, then the gate exits 2 without a verdict.

**E7-S2 (M). CI workflow.** As the owner, I want lint, types, tests, security scans and the gate in GitHub Actions with pinned actions and read-only permissions.

## E8. Cost and latency

**E8-S1 (M). Per-task monitoring.** As an eval lead, I want tokens, cost and latency per task and p50/p95 per configuration, labeled billed or projected and measured or simulated.
- Given ceilings in the gate config, when cost per task or p95 latency exceeds them, then the gate exits 1.

## E9. Reporting and dashboard

**E9-S1 (M). Report.** As a reviewer, I want JSON and Markdown reports with provenance, with untrusted text escaped in Markdown.

**E9-S2 (M). Dashboard.** As a reviewer, I want a single-file dashboard I can open offline that shows intervals against planted truth, real-trace findings, failure types, cost and latency, framed as calibration telemetry, not a race.
- Given the dashboard, when opened at 360 px, 390 px and 1440 px, then nothing overlaps or is cut off, every control works by mouse and keyboard, and reduced motion is respected.
- Given hostile strings in the report (script tags, U+2028), then nothing executes and the text shows literally.

## E10. Security and operations

**E10-S1 (M). Secrets.** As the owner, I want keys only from the environment and redacted from traces.
- Given a key-like string in a tool result, then the stored trace shows it redacted; and no expected answer in any suite matches a redaction pattern.

**E10-S2 (M). Sandboxed tools.** As the owner, I want tools that cannot touch the host or hang the harness.
- Given calculator input with names, attributes, complex results, huge powers or overflow, then only `CalculatorError` escapes, within a time bound.
- Given a schema with an unknown type or keyword, then loading fails.

**E10-S3 (M). Supply chain.** As the owner, I want pinned actions, hash-locked CI tools and scans in CI.

**E10-S4 (M). Offline guarantee.** As the owner, I want the offline pipeline to fail on any network connection attempt.

## E11. Docs and packaging

**E11-S1 (M).** As a reviewer, I want a README with a "What is real, what is simulated" table, a two-page write-up, a 3-minute demo script, a statistics note and an audit that ties each claim to evidence and sources.

**E11-S2 (M).** As a user, I want `pip install .` to give me an `agent-eval` command, and a container image definition for cloud runs.
