# Agent Eval Harness: measuring tool-using agents with honest error bars

Saminathan Labs, December 2026. Two-page summary. Methods: [STATISTICS.md](STATISTICS.md). Evidence: [AUDIT.md](../AUDIT.md).

## The problem

Teams that build tool-using agents change a prompt, a model or a tool and decide from one run of a few dozen tasks whether it helped. Agents are stochastic, so that decision is mostly noise: one run of 50 tasks at a 50% pass rate has a 95% interval about 28 points wide. On top of that, LLM judges are used as ground truth without being checked against people, "it failed" says nothing about what to fix, and nothing in CI stops a regression.

## What I built

A Python package and CLI (`agent-eval`) that runs agents on versioned, checksummed task suites k times per task, grades every attempt, and reports:

1. **Pass rates with 95% intervals** that treat the task, not the attempt, as the unit, plus pass@k (capability) and pass^k (reliability).
2. **Paired comparisons** on shared tasks with common random numbers.
3. **A regression gate** for CI: exit 1 when the whole 95% interval of the paired difference is below a 2-point tolerance, exit 2 on any bad input, and the minimum detectable effect printed on every run.
4. **Judge agreement**: Cohen's kappa with a bootstrap interval and a 0.6 bar, plus a blind human-labeling workflow.
5. **A failure taxonomy** with evidence for every failed attempt.
6. **Cost and latency** per task, p50, p95 and cost per success, each labeled with its basis.
7. **A self-contained dashboard** (one HTML file, strict Content Security Policy, works offline).

Scope: 76 tasks (40 from the Berkeley Function Calling Leaderboard, 36 synthetic multi-step tasks over a product catalog, orders and an offline website with prompt-injection pages), three agent configurations, 5 attempts each. The core uses only the Python standard library and PyYAML.

## What is real and what is simulated

I had no API budget and could not download a local model, so I separated three kinds of evidence and never mixed them:

| Evidence | Source |
|---|---|
| Does the harness measure correctly? | Simulated agents with planted, known per-task success rates, run through the real agent loop, tools and checkers |
| How do real models behave? | Recorded τ-bench trajectories of gpt-4o and Claude 3.5 Sonnet, published by the τ-bench authors |
| Can the agreement method be trusted? | PandaLM's 999 items with 3 human annotators |

The simulated agents are calibration instruments, not models, and are never ranked.

## Findings

**1. Naive error bars are wrong, and the harness's are close to right.** In a seeded simulation grid (5, 20 and 80 tasks; true rates 0.02, 0.5 and 0.98; 1,000 repetitions each), the task-clustered interval covered the truth 92.4% to 98.7% of the time. A Wilson interval that treats every attempt as independent covered it only 84.1% to 89.6%. In the demo run, all six configuration and suite intervals contained their planted rate.

**2. Real models: a clear gap on one domain, none on the other.** On τ-bench retail (115 tasks), Claude 3.5 Sonnet passed 69.2% (62.8 to 75.0) against gpt-4o's 60.4% (53.0 to 67.4); paired on the same tasks the gap is +8.8 points (+2.5 to +15.1). On airline (50 tasks) the gap of +4.0 points (−5.7 to +13.7) includes zero. A leaderboard would have reported both as wins.

**3. Reliability is the real problem.** Single-try success overstates what a user sees. Asking all 4 tries to pass, retail drops to 38.3% (gpt-4o) and 46.2% (Sonnet), and airline to 20.0% and 22.4%. Comparing pass^k needs the same k for both models: τ-bench ran Sonnet 8 times and gpt-4o 4 times per task, and the default pass^8 for Sonnet (35.7%) would make it look worse than gpt-4o's pass^4 on retail.

**4. Most real failures are wrong arguments to a write.** I classified all 797 failed τ-bench attempts by comparing the agent's write calls with the dataset's own ground-truth actions, so the taxonomy is checked against something other than itself. A write with the wrong arguments was the top type in every run (317, 40%), then making none of the required writes (168), and calling a write tool the task never needed (132). Only 2 attempts (0.3%) fell into the catch-all type. For an agent team this points at argument grounding and confirmation before writes, not at tool selection.

**5. Off-the-shelf judges fail the bar.** The harness reproduces PandaLM's published inter-annotator kappas (0.852, 0.879, 0.862) and then finds that both recorded LLM judges disagree with the human majority too often: GPT-3.5 at κ = 0.476 (0.429 to 0.520) and PandaLM-7B at 0.435 (0.390 to 0.482), both under 0.6. A judge should be measured before it is trusted.

**6. The gate is sensitive where it says it is.** It passes a no-op change on a new seed and blocks a planted 10-point regression on both suites (−8.0 and −10.6 points). In 1,000-repetition simulations with 40 tasks, it blocks a true 10-point drop 98.6% of the time with shared seeds and 50.3% with independent seeds, and blocks a no-op 1.1% of the time with independent seeds. Every gate run prints its minimum detectable effect (about 12 points for the no-op comparison), so a team knows when a pass means "no regression" and when it means "too small an eval to tell".

## How it is built

1. **Engineering.** Typed package (mypy strict), 821 tests at 99% line coverage on Python 3.11 and 3.12, ruff, a network-blocking test fixture, property tests for the calculator and schema validator, and determinism tests (concurrency 1 and 8 give identical results).
2. **Security.** Keys only from the environment; one trace writer redacts key-like strings; tools run on a read-only in-memory world with a bounded AST calculator and a fail-closed schema validator; the dashboard escapes all data and runs under a hash-based CSP with no network access; CI pins actions by commit SHA, installs tools from a hash-locked file and runs bandit, pip-audit and a secret scan.
3. **Cost safety.** Paid runs are off by default and need an explicit flag, a positive budget and a key. A shared ledger reserves the worst-case cost of each call before it is made, so concurrent workers cannot overshoot.
4. **Provenance.** Every vendored file is pinned to an upstream commit with its sha256 and license in a manifest that is checked on every load.
5. **Process.** Product requirements, epics and stories, design spec and architecture came first, each checked in a product review and an engineering review before code ([design review](design-review.md)); a hands-on browser test with screenshots and an audit that maps every acceptance criterion to evidence came last.

## Limits

1. No live model ran. The Anthropic adapter is tested against SDK-shaped fakes, and real-model findings come from 2024 trajectories.
2. The in-domain judge is not validated: that needs 100 or more labels from a person, and the workflow for them is ready.
3. The synthetic website is offline and small; it does not measure robustness on the real web.
4. Fixture cost is projected from published prices and fixture latency is simulated.

## What I would do next

1. Collect 120 in-domain labels and publish the judge's kappa.
2. Run the three Claude configurations live with a small budget, using the same tasks and seeds.
3. Add sharding and resume, already designed, for runs that do not fit one machine.
