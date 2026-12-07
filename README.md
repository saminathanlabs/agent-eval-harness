# Agent Eval Harness

Evaluate tool-using AI agents the way you would run an experiment: many attempts per task, pass rates with 95% confidence intervals, a judge that is checked against human labels, a failure taxonomy with evidence, cost and latency per task, and a paired regression gate that blocks a change in CI.

Portfolio project by Saminathan Labs. MIT license. Python 3.11 and 3.12.

## What is real and what is simulated

Read this before any number below.

| Evidence | Source | What it proves | What it does not prove |
|---|---|---|---|
| Harness runs (76 tasks × 3 configurations × 5 attempts) | **Simulated agents** with planted, known per-task success rates, run through the real agent loop, tools and checkers | The intervals cover the known truth; the gate blocks a planted regression and passes a no-op | Anything about a real model. These are not model results and are never ranked |
| τ-bench analysis | **Real recorded trajectories** of gpt-4o and Claude 3.5 Sonnet (Oct 2024), published by the τ-bench authors (MIT) | The statistics and the failure taxonomy on real model behavior | Current model quality (these runs are from 2024) |
| Judge agreement | **Real human labels**: PandaLM test set, 999 items, 3 annotators (Apache-2.0) | The kappa method reproduces the published human agreement and rejects two weak recorded judges | That an in-domain judge for these suites is valid. That needs at least 100 human labels (see [docs/LABELING.md](docs/LABELING.md)) |
| Cost | **Projected** from token counts × the published Anthropic price table (retrieved 2026-12-07) | The cost and latency plumbing and the per-task, p50, p95 and cost-per-success views | A real bill. Nothing in this repository called a paid API |
| Latency | **Simulated** for the fixture agents | The latency plumbing and labels | Real latency |

No API key was used and no money was spent to produce anything in this repository.

## Results at a glance

**1. Real models (τ-bench recorded trajectories), 95% task-clustered intervals**

| Model | Domain | Tasks × trials | Pass rate (95% CI) | pass^4 (all 4 trials pass) |
|---|---|---|---|---|
| gpt-4o | airline | 50 × 4 | 42.0% (32.1 to 52.6) | 20.0% |
| gpt-4o | retail | 115 × 4 | 60.4% (53.0 to 67.4) | 38.3% |
| Claude 3.5 Sonnet | airline | 50 × 8 | 46.0% (36.0 to 56.3) | 22.4% |
| Claude 3.5 Sonnet | retail | 115 × 8 | 69.2% (62.8 to 75.0) | 46.2% |

Paired on the same tasks, Claude 3.5 Sonnet is ahead on retail by +8.8 points (95% CI +2.5 to +15.1). On airline the gap of +4.0 points (−5.7 to +13.7) is not distinguishable from zero with 50 tasks. Reliability is much lower than single-try success: no configuration passes all 4 tries on more than half its tasks. The most common real failure, in all four runs, is a write with the wrong arguments: 317 of 797 failed attempts (40%). Next come making none of the required writes (168) and calling a write tool the task never needed (132).

**2. Judge agreement on human labels (PandaLM)**

| Pair | Cohen's kappa (95% CI) | Verdict |
|---|---|---|
| Human annotator pairs | 0.852, 0.879, 0.862 | Reproduces the published 0.85, 0.88, 0.86 |
| GPT-3.5 judge vs human majority | 0.476 (0.429 to 0.520) | Fails the 0.6 bar |
| PandaLM-7B judge vs human majority | 0.435 (0.390 to 0.482) | Fails the 0.6 bar |

**3. The harness checked against a known truth (simulated agents)**

- All 6 configuration × suite intervals contain the planted rate.
- Over a seeded grid, the task-clustered interval covers the truth 92.4% to 98.7% of the time; a naive Wilson interval that treats attempts as independent covers only 84.1% to 89.6%.
- The gate passes a no-op change on a new seed and blocks a planted 10-point regression on both suites (exit 1, difference −8.0 and −10.6 points).
- With shared seeds the gate blocks a true 10-point drop 98.6% of the time and a zero drop 0.0% of the time (40 tasks, 5 attempts, tolerance 2 points).

Full numbers: [evidence/demo/fixtures/report.md](evidence/demo/fixtures/report.md). Method: [docs/STATISTICS.md](docs/STATISTICS.md). Two-page summary: [docs/WRITEUP.md](docs/WRITEUP.md).

## Quick start

Everything below runs offline and spends nothing.

```bash
git clone https://github.com/saminathanlabs/agent-eval-harness.git
cd agent-eval-harness
make install                      # .venv with the hash-locked dev set, package in editable mode
make demo                         # full pipeline into runs/demo (about 30 seconds)
open runs/demo/dashboard.html     # or xdg-open on Linux
```

Without make:

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install .
agent-eval suites verify
agent-eval demo --out runs/demo --reps 1000
```

With Docker:

```bash
docker build -t agent-eval-harness .
docker run --rm agent-eval-harness --version
docker run --rm agent-eval-harness suites verify
```

The image is a Linux image for `linux/amd64` and `linux/arm64`. It is meant to run on Linux (including Ubuntu), on macOS with Intel or Apple silicon through Docker Desktop, and on Windows through Docker Desktop with the WSL 2 backend. The CI `docker` job builds it for both platforms and runs `--version` and `suites verify` on each. That job passed in [CI run 47912284113](https://github.com/saminathanlabs/agent-eval-harness/actions/runs/47912284113) on commit `125929c`. No prebuilt image is published.

The demo runs the three simulated configurations, builds the report, runs the coverage and gate-power simulations, writes a baseline, runs the two gate checks (no-op and planted regression) and builds the dashboard.

## Command line

| Command | What it does |
|---|---|
| `agent-eval suites list` / `verify` | List the bundled suites; check every data file against its sha256 manifest |
| `agent-eval run CONFIG` | Run every agent in a YAML config on its suites, k attempts per task |
| `agent-eval report RUN_DIR` | Write `report.json` and `report.md` (intervals, pass^k, taxonomy, cost, latency, references) |
| `agent-eval simulate --out FILE` | Coverage grid, gate power and harness-coverage simulations |
| `agent-eval baseline RUN_DIR --config NAME --out FILE` | Freeze per-task counts and suite hashes as a gate baseline |
| `agent-eval gate --baseline FILE --run-dir DIR --config NAME` | Exit 0 pass, 1 block, 2 invalid input; prints the MDE |
| `agent-eval dashboard --report FILE --out FILE` | Self-contained HTML dashboard |
| `agent-eval taubench` | Analyze the vendored τ-bench trajectories |
| `agent-eval agreement` | Judge agreement on the PandaLM human labels |
| `agent-eval label sample` / `import` | Blind human-labeling sheet and agreement import |
| `agent-eval demo --out DIR` | The whole offline pipeline in one folder |

## Task suites (76 tasks, sha256-pinned)

| Suite | Tasks | Source | Checking |
|---|---|---|---|
| `bfcl` | 40 | Berkeley Function Calling Leaderboard v4 `simple_python`, every 10th item (0 to 390), gorilla commit `6ea5797`, Apache-2.0 | Structured comparison of the first call against the official possible answers |
| `ops` | 36 | Synthetic, written for this repository: product catalog, orders and a small offline website with prompt-injection pages | Deterministic checkers: number, contains, set, state change, abstain, injection, rubric |

The `ops` suite covers catalog lookups (8), order questions (8), web pages (6), prompt injection (4), impossible requests that must be refused (4), write actions such as cancel and return (4) and rubric-graded answers (2). Tools run over a read-only in-memory world with seeded transient faults.

## Live models (documented, not run here)

`configs/live-anthropic.yaml` runs Claude Opus 5.5, Sonnet 5.5 and Haiku 5.5 through the official Anthropic SDK. It is off by default and refuses to start unless all three are true:

1. `allow_paid: true` in the config, or `AEH_ALLOW_PAID=1`.
2. A positive `budget_usd`, or `AEH_BUDGET_USD`.
3. An API key in the environment (`pip install ".[anthropic]"` first).

A shared spend ledger reserves the worst-case cost of every call before it is made, so concurrent workers cannot overshoot the budget.

## Security

- No secrets in code, config or history. Keys come only from the environment; `.env.example` lists names only.
- One trace writer redacts key-like strings before anything touches disk.
- Tools are sandboxed: a bounded AST calculator, a read-only in-memory world, no network, no host files. Tool arguments are validated by a fail-closed JSON-schema subset.
- The dashboard embeds escaped JSON under a hash-based Content Security Policy with `connect-src 'none'`.
- CI pins every action by commit SHA, installs tools from a hash-locked file and runs bandit, pip-audit and a secret scan.

See [SECURITY.md](SECURITY.md) and the threat model in [docs/03-architecture.md](docs/03-architecture.md#6-security-model).

## Quality

821 tests, 99% line coverage, ruff, mypy strict, bandit, pip-audit, a secret scan and a colour contrast check, on Python 3.11 and 3.12. `make lint format-check type cov security` runs the same checks as the CI `quality` and `test` jobs. A separate CI job builds the Docker image for `linux/amd64` and `linux/arm64` and runs it on both. The dashboard passes 39 of 39 hands-on browser checks at four screen widths ([test report](docs/05-test-report.md)). Every acceptance criterion is mapped to its evidence in [AUDIT.md](AUDIT.md).

## Repository layout

```
src/agent_eval_harness/      package: runner, agent loop, providers, checkers, stats, gate, judge,
                             agreement, taxonomy, τ-bench importer, report, dashboard, CLI
src/agent_eval_harness/data/ frozen suites, synthetic world and site, τ-bench and PandaLM data,
                             MANIFEST.json (sha256, source, license), pricing table
configs/                     fixtures.yaml, gate-noop.yaml, gate-regressed.yaml, live-anthropic.yaml
baselines/                   committed gate baseline (reliable simulated agent)
evidence/demo/               the demo run cited in the docs: reports, traces, decisions, dashboard
docs/                        PRD, epics, design, architecture, design review, statistics,
                             write-up, demo walkthrough, labeling guide, browser test report
labels/                      model reference labels for the 120-item labeling sample
tests/                       unit, property and integration tests (network blocked)
scripts/                     pinned data fetch with sha256 checks, secret scan
```

## Documents

| Phase | Document |
|---|---|
| Product | [docs/01-prd.md](docs/01-prd.md), [docs/epics-and-stories.md](docs/epics-and-stories.md) |
| Design | [docs/02-design.md](docs/02-design.md) |
| Architecture | [docs/03-architecture.md](docs/03-architecture.md), [docs/design-review.md](docs/design-review.md) |
| Method | [docs/STATISTICS.md](docs/STATISTICS.md), [docs/LABELING.md](docs/LABELING.md) |
| Test | [docs/05-test-report.md](docs/05-test-report.md) |
| Audit | [AUDIT.md](AUDIT.md) |
| Communication | [docs/WRITEUP.md](docs/WRITEUP.md), [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) |
| Process | [BRANCHES.md](BRANCHES.md), [CHANGELOG.md](CHANGELOG.md), [NOTICE](NOTICE) |

## Limits

1. No live model was run. Real model behavior comes only from recorded 2024 τ-bench trajectories.
2. The in-domain judge is not validated against people. The agreement method is validated on PandaLM, which is a different task (three-way pairwise preference). Two different models labeled the 120-item blind sample as reference labels ([labels/](labels/)); where they agree (119 items) they match the harness verdict on every item. These are model labels, not human labels. The owner reviewed the one item the models disagree on and labeled it fail, which also matches the harness.
3. The `ops` web is synthetic and offline; it does not measure robustness on the real web.
4. Cost is projected and fixture latency is simulated. Both are labeled everywhere they appear.
