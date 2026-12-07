# 01. Product Requirements: Agent Eval Harness

| Field | Value |
|---|---|
| Status | v2, approved for build after review |
| Date | 2026-12-07 |
| Owner | saminathanlabs |
| Phase | 1 of 6 (product, design, architecture, build, test, audit) |
| Related | [Epics and stories](epics-and-stories.md), [Design](02-design.md), [Architecture](03-architecture.md), [Design review](design-review.md) |
| Change log | v1 drafted; v2 applies the [design review](design-review.md); v2.1 names the spend switch as built (NFR-02, E3 story); v2.2 records the owner's decision to publish the repository after v0.1.0 (constraint 2, non-goal 5) |

## 1. Problem

Teams that build tool-using AI agents change prompts, models and tools every week, and they decide whether a change helped from one run of a handful of examples. Agents are stochastic, so that decision is mostly noise. Four gaps make it worse:

1. **No uncertainty.** A pass rate from one run of 50 tasks has a 95% interval up to 28 points wide (±1.96·√(0.25/50) ≈ ±0.139 at a 50% rate). Teams ship regressions that a second run would have shown.
2. **Unvalidated judges.** LLM-as-judge scores are used as ground truth without anyone measuring how often the judge agrees with a person.
3. **No failure vocabulary.** "It failed" does not say whether the agent called the wrong tool, used a wrong argument, stopped halfway or obeyed text injected by a web page, so nobody knows what to fix first.
4. **No gate.** Nothing in CI stops a change that makes the agent worse, and nobody watches cost or latency per task until the bill arrives.

## 2. Product

Agent Eval Harness is a Python package and CLI that runs agents against versioned task suites many times, grades every attempt, and reports pass rates with confidence intervals, judge agreement with human labels, failure types, cost and latency. A paired regression gate turns those numbers into a CI pass or fail, and a self-contained dashboard makes them readable in under a minute.

The harness is evaluated as carefully as the agents it measures. Fixtures with planted, known success rates show whether the intervals cover the truth and whether the gate catches a regression of known size. Recorded trajectories from real models, published by the τ-bench authors, show the statistics and the failure taxonomy on real behavior at zero cost.

## 3. Users

| Persona | Need | Primary surface |
|---|---|---|
| Agent engineer | Know whether a prompt, model or tool change helped, with a number they can defend | CLI, dashboard |
| Eval or ML lead | Trust the grader, track failure types and cost over time | Report, judge agreement, dashboard |
| CI pipeline | A deterministic pass or fail with a reason | `agent-eval gate` exit code |
| Reviewer (hiring manager, peer) | See rigor quickly: method, evidence, honest limits | README, write-up, AUDIT.md, dashboard |

## 4. Goals and success metrics

| ID | Goal | Metric | Target |
|---|---|---|---|
| G1 | Defensible pass rates | 95% CI on every reported rate; coverage of the true rate measured by simulation | CI on 100% of rates; coverage reported for every grid cell, near 95% |
| G2 | Trustworthy grading method | Cohen's kappa with CI, applied to ≥ 100 human-labeled items | Method reproduces published inter-annotator kappas; 0.6 bar applied to recorded judges |
| G3 | Actionable failures | Every failed attempt gets one type with the evidence that triggered it | 100% typed; share of `other` reported |
| G4 | Safe changes | Gate blocks a planted regression and passes a no-op on a different seed | Both demonstrated in CI; false-block rate, power and minimum detectable effect (MDE) published |
| G5 | Cost awareness | Cost and latency per task, p50 and p95 per configuration, cost per success | Reported for every run, labeled billed or projected and measured or simulated |
| G6 | Zero cost by default | Spend on a default run | $0.00, enforced in code |
| G7 | Real evidence | At least one finding computed from real model trajectories | Reported with CI in the write-up |

## 5. Scope

### In scope (v0.1)

1. **Task suites.** A public benchmark slice (Berkeley Function Calling Leaderboard v4, `simple_python`, Apache 2.0) and a synthetic multi-step tool world with three domains: product catalog, orders, and a small offline website that includes prompt-injection pages. Frozen to JSONL with a sha256 manifest.
2. **Agent configurations.** A provider-agnostic agent loop with three providers: the official Anthropic SDK (opt-in, never run here), a fixture provider with planted per-task success rates, and a replay provider for recorded trajectories.
3. **Real trajectories.** τ-bench historical trajectories (MIT license, pinned commit, checksummed) for two models on two domains, imported as recorded traces.
4. **Runner.** k attempts per task per configuration (default k = 5), common random numbers across configurations, seeded fault injection, concurrency, per-episode step limit and deadline, a shared spend ledger.
5. **Statistics.** Pass rate with task-clustered standard errors and t critical values, design-effect Wilson interval, task bootstrap check, paired differences, pass@k and pass^k, minimum detectable effect.
6. **Judge.** LLM judge with rubric and structured verdict (sees only the task, rubric and final answer), plus an offline rubric judge. Agreement tooling: Cohen's kappa with cluster bootstrap CI, validated on the PandaLM human-labeled test set (Apache 2.0). Labeling workflow to sample and import in-domain human labels.
7. **Failure taxonomy.** Deterministic rules with evidence for the synthetic suites, and rules based on τ-bench's own ground-truth actions for the real trajectories.
8. **Regression gate.** One paired rule with a tolerance, exit codes 0, 1 and 2, baseline file with per-task counts and suite hashes; GitHub Actions workflow.
9. **Monitoring.** Tokens, cost and latency per task with their basis.
10. **Reporting.** JSON and Markdown reports; a self-contained HTML dashboard in the Motion Lab "Race Telemetry" style, framed as calibration telemetry, not a leaderboard.
11. **Engineering.** Installable package, typed code (mypy strict), tests at ≥ 85% coverage, CI on Python 3.11 and 3.12, security scans, container image definition, docs (write-up, demo script, statistics, audit).

### Deferred (designed, not built in v0.1)

| Item | Why deferred |
|---|---|
| Sharding (`--shard i/n`) and `merge` | No multi-machine runs here; untested code would be a liability |
| Resume of interrupted runs | Offline runs finish in seconds; live runs are the case that needs it |
| OpenAI-compatible adapter (Ollama, vLLM) | No local model was available in the build environment, so it could not be tested |
| Pairwise judge mode | Never runs here; agreement method is validated on PandaLM labels instead |
| Dependabot, Python 3.10 and 3.13 in CI | Hygiene with little signal on a portfolio repository with no users; 3.11 and 3.12 are tested |
| In-domain judge kappa | Needs ≥ 100 labels from a person; tooling ships, the number is not claimed |
| Live model runs | Cost money; adapter ships with tests against SDK-shaped fakes |

### Non-goals

1. Training or fine-tuning agents.
2. A hosted service, database or multi-tenant UI. Artifacts are files.
3. Browsing the live internet from evaluated agents.
4. Ranking commercial models. Fixture numbers are not model results.
5. Spending money, or publishing anything during the build. The repository stayed private until the owner decided to publish it after v0.1.0.

## 6. Requirements

### Functional

| ID | Requirement | Priority |
|---|---|---|
| FR-01 | Load suites from versioned JSONL with a sha256 manifest; refuse a suite whose hash does not match | Must |
| FR-02 | Ship ≥ 50 tasks from public or synthetic sources, each with a deterministic checker or a rubric | Must |
| FR-03 | Run ≥ 3 agent configurations on the same tasks with the same seeds (common random numbers) | Must |
| FR-04 | Run each task k = 5 times per configuration by default; k configurable | Must |
| FR-05 | Record a full trace per attempt: model turns, tool calls, tool results, errors, timing, tokens, status | Must |
| FR-06 | Report pass rate with a 95% CI per configuration, per category and per suite | Must |
| FR-07 | Report pass@k and pass^k per configuration | Should |
| FR-08 | Compare two configurations with a paired difference and its CI | Must |
| FR-09 | LLM judge with rubric and structured verdict; judge input limited to task, rubric and delimited final answer; offline rubric judge for tests | Must |
| FR-10 | Compute Cohen's kappa with a bootstrap CI, raw, positive and negative agreement; fail calibration below 0.6 | Must |
| FR-11 | Sample ≥ 100 attempts for human labeling, stratified by configuration and outcome, and import labels | Must |
| FR-12 | Import recorded real-model trajectories (τ-bench) with pinned source and checksums, and classify every failure with evidence | Must |
| FR-13 | Gate: exit 1 when the upper bound of the 95% CI of the paired difference (candidate minus baseline) is below minus the tolerance, or when a cost or latency ceiling breaks; exit 2 on any data or contract error; print the MDE | Must |
| FR-14 | Track cost and latency per task, p50 and p95 per configuration, cost per success, each with its basis | Must |
| FR-15 | Generate a dashboard as a single HTML file that works offline | Must |
| FR-16 | Validate the harness on fixtures: planted vs estimated rate, CI coverage across seeds, gate false-block rate and power | Must |

### Non-functional

| ID | Requirement |
|---|---|
| NFR-01 Security | No secrets in code, config or history; keys only from environment variables; redaction at the single trace writer; tools sandboxed (bounded AST calculator, read-only in-memory world, no network, no host files); tool schemas validated fail-closed; dashboard data escaped and served under a strict Content Security Policy |
| NFR-02 Cost | Paid providers refuse to run without an explicit spend switch (`allow_paid: true` in the config or `AEH_ALLOW_PAID=1`) and a positive budget (`budget_usd` or `AEH_BUDGET_USD`); one shared ledger reserves worst-case cost before every call, judge calls included |
| NFR-03 Reproducibility | Same config and seed give identical results at any concurrency; every run writes a manifest with config hash, suite hashes, package version and git commit |
| NFR-04 Quality | Ruff, mypy strict on the package, pytest with ≥ 85% line coverage, CI on Python 3.11 and 3.12 |
| NFR-05 Supply chain | GitHub Actions pinned by commit SHA; CI installs dev tools from a hash-locked file; pip-audit, bandit and a secret scan in CI; data licenses recorded next to vendored data |
| NFR-06 Portability | Pure Python core (stdlib + PyYAML); Linux, macOS and container; config by file and environment |
| NFR-07 Performance | Offline fixture evaluation of 76 tasks × 3 configurations × 5 attempts finishes in under 60 seconds on a laptop |
| NFR-08 Accessibility | Dashboard readable from 360 px wide, keyboard reachable, respects reduced motion, AA contrast for text |

## 7. Acceptance criteria (audited in AUDIT.md)

| ID | Criterion | Evidence expected |
|---|---|---|
| AC-01 | ≥ 50 tasks from public benchmark or synthetic data, checksummed | Suite manifest, `agent-eval suites verify` output |
| AC-02 | ≥ 3 agent configurations evaluated on the same tasks | Run manifest and report (three fixture configurations; two real models from recorded trajectories) |
| AC-03 | Every task run 5 times per configuration | Report counts: tasks × configurations × 5 |
| AC-04 | Pass rate with 95% CI per configuration, with measured coverage | Report, dashboard, docs/STATISTICS.md |
| AC-05 | The agreement method, applied to ≥ 100 human-labeled items, reproduces the dataset's published inter-annotator kappas and applies the 0.6 bar to recorded judges. The in-domain judge is not claimed as validated | PandaLM agreement report, agreement tests, labeling workflow tests |
| AC-06 | Failure taxonomy from real traces with counts per type | τ-bench taxonomy report, classifier tests |
| AC-07 | CI gate blocks a planted regression and passes a no-op on a different seed, using the paired rule; false-block rate, power and MDE published | Gate tests, CI log, docs/STATISTICS.md |
| AC-08 | Cost and latency per task, with basis labels | Report columns, dashboard panel |
| AC-09 | Dashboard | HTML file, manual browser test log with screenshots |
| AC-10 | Installable package with CLI | `pip install .` and `agent-eval --help` output |
| AC-11 | Tests and CI | pytest and coverage output, workflow file |
| AC-12 | Security controls | Scan outputs (bandit, pip-audit, secret scan), SECURITY.md, sandbox, schema, redaction and XSS tests |
| AC-13 | Two-page write-up and 3-minute demo script | docs/WRITEUP.md, docs/DEMO_SCRIPT.md |
| AC-14 | Zero spend, nothing public during the build | Spend guard tests, repository visibility check before each push |

## 8. Constraints and assumptions

1. No money: no paid API calls. Live model runs are documented and opt-in.
2. Private during the build: nothing was published while the work was in progress. Publishing afterwards was the owner's decision and followed a secret scan of the full history.
3. Public or synthetic data only. Nothing from any employer, client or private source.
4. The build environment had no access to local model weights (Ollama or Hugging Face), so no LLM agent or judge runs in the recorded evidence. Fixtures exercise the harness; real model behavior comes from recorded public trajectories.
5. The in-domain judge is not validated in v0.1. The agreement method is validated on a public human-labeled set, and the labeling workflow is ready for human labels.

## 9. Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Fixture numbers mistaken for model results | Credibility | Call them fixtures with known true rates; never rank them; "What is real, what is simulated" table before any number in README and write-up; basis labels in every chart |
| Taxonomy validated only on its own generator | Circular evidence | Primary taxonomy evidence is on real τ-bench traces against the dataset's own ground-truth actions |
| Public judge set is a different task (three-way pairwise preference) | Kappa does not transfer to the in-domain judge | Claim only that the method reproduces published human agreement and rejects a weak recorded judge |
| Statistics misapplied | Wrong ship decisions | Clustered SE with t critical values; design-effect Wilson near 0 and 1; tests against hand-computed values; coverage simulation |
| Gate too weak to catch small regressions | False confidence | Publish power curve and MDE; print MDE on every gate run |
| Prompt injection through tool output reaches a grader | Corrupted grades | Injection tasks use deterministic checkers; judge sees only the final answer, delimited; grader-injection test |
| Cost runaway on live runs | Money | Default-deny spend, shared ledger with worst-case reservation, dry-run estimate |

## 10. Milestones

1. Planning: PRD, epics and stories, architecture, a product review and an engineering review, changes recorded.
2. Design: dashboard spec.
3. Build: core, suites, providers, runner, stats, judge and agreement, taxonomy, gate, report, dashboard.
4. Quality: tests, CI, security scans, fixture validation, τ-bench analysis, baseline.
5. Test: hands-on browser pass with screenshots.
6. Audit and handover: AUDIT.md, write-up, demo walkthrough, push to the repository.
