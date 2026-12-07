# 03. Architecture: Agent Eval Harness

| Field | Value |
|---|---|
| Status | v3, as built (v2 was approved for build after review; v3 records where the build differs, see section 11) |
| Date | 2026-12-07 |
| Inputs | [PRD](01-prd.md), [Epics and stories](epics-and-stories.md), [Design](02-design.md) |
| Review | [Design review](design-review.md): findings and the change made for each |

## 1. Overview

A single Python package with a pipeline of pure stages connected by files. Every stage reads and writes plain JSON or JSONL, so any stage can be rerun, inspected or replaced.

```
 configs/*.yaml ─► config ─► suites (verify sha256) ─► runner ─────────────────────► traces.jsonl
                                  │                   │ jobs = config × task × attempt
                                  │                   │ seed = sha256(base, task, attempt), same for every config
                                  │                   ▼
                                  │            agent loop ◄─► provider (anthropic | fixture | scripted)
                                  │                   │
                                  │                   ▼
                                  │            toolbox (read-only world, bounded calculator, seeded faults)
                                  ▼
                           checkers / judge ─► results.jsonl ─► report (stats, taxonomy, cost, latency)
                                                                    │              │
 τ-bench trajectories ─► importer (pinned, sha256) ─► traces ───────┘              ▼
 PandaLM labels ───────► agreement ─────────────────────────────────►  dashboard.html   gate ─► exit 0 / 1 / 2
```

## 2. Components

| Module | Responsibility | Depends on |
|---|---|---|
| `types` | Dataclasses: `Task`, `ToolSpec`, `Event`, `Trace`, `Result`, `Usage`; status and outcome constants; `schema_version` | stdlib |
| `schema` | JSON-schema subset for tool arguments; fails closed on unknown types or keywords; bool is never a number | stdlib |
| `safe_math` | Calculator over an AST allow-list; bounds magnitude and integer bit length after every operation; rejects complex and non-finite values | stdlib |
| `redact` | Masks key-like strings; applied once, in the single trace writer | stdlib |
| `config` | YAML (`safe_load`) to typed `RunConfig`; `AEH_*` environment overrides; strict key validation | PyYAML |
| `suites` | Registry, sha256 manifest, BFCL adapter (type map, reversible name map), ops world and generator | `types`, `schema` |
| `toolbox` | Tools over a read-only world plus a per-episode change log; seeded transient faults keyed by `hashlib` on (seed, tool, canonical args, call index) | `suites`, `safe_math` |
| `checkers` | Deterministic graders: number, set, contains, state, abstain, injection, rubric, and BFCL (first call's name and arguments compared as data with the official possible answers, never `eval`) | `types` |
| `agent` | Provider-agnostic loop: validate call, execute, return results; stop on answer, step limit, deadline, refusal or provider error | `providers` |
| `providers.anthropic` | Official SDK, manual tool loop | optional extra |
| `providers.fixture` | Planted per-task success rates; acts through the loop like a model; seeded failure modes | `toolbox` |
| `providers.scripted` | Fixed turns for tests | stdlib |
| `taubench` | Importer for τ-bench historical trajectories; provenance and checksums | stdlib |
| `runner` | Job planning, common random numbers, thread pool, single writer thread, shared spend ledger | above |
| `stats` | t quantiles, clustered SE, design-effect Wilson, task bootstrap, paired differences, pass@k, pass^k, MDE | stdlib |
| `simulate` | Coverage and gate power simulations for docs/STATISTICS.md | `stats` |
| `judge` | LLM judge (structured verdict, delimited answer) and offline rubric judge | `providers` |
| `agreement` | Cohen's kappa, cluster bootstrap CI, raw, positive and negative agreement, Landis and Koch label; PandaLM validation; labeling sample and import | stdlib |
| `taxonomy` | Ordered rules with evidence: one rule set for ops and BFCL traces, one for τ-bench traces | `types` |
| `pricing`, `metrics` | Price table with source and date; tokens, cost, latency p50/p95, cost per success, basis labels | `types` |
| `report` | `report.json` and `report.md` (escaped) with provenance | analysis modules |
| `gate` | Paired gate over per-task counts; contract checks; exit codes; GitHub step summary | `stats` |
| `dashboard` | One self-contained HTML file from `report.json` | `report` |
| `cli` | `agent-eval` entry point | all |

## 3. Data model

All records are UTF-8 JSON or JSONL and carry `schema_version`.

1. **Task**: `id`, `suite`, `category`, `prompt`, `tools[]` (name, description, JSON schema), `check` (checker spec or rubric), `solution` (reference plan for the oracle, never sent to providers), `max_steps`, `source`.
2. **Trace** (one attempt): `suite`, `task_id`, `config`, `attempt`, `seed`, `agent_kind` (`simulated`, `live` or `recorded`), events (`model`, `tool_call`, `tool_result`, `error`), final answer, `status` (no default; one of `completed`, `max_steps`, `timeout`, `refusal`, `provider_error`, `harness_error`), usage (input, output, cache-read and cache-write tokens), cost and `cost_basis` (`billed`, `projected`, `none`), latency and `latency_basis` (`measured`, `simulated`, `none`). Key: `(suite, task_id, config, attempt)`.
3. **Result**: outcome (`pass`, `fail`, `excluded`), grader, checker code and reason, failure type and evidence, cost, latency, steps.
4. **Outcome mapping**: `completed` is graded; `max_steps`, `timeout` and `refusal` are failures; `provider_error` and `harness_error` are excluded and lower the completion rate.
5. **Run manifest**: config hash, suite hashes, package version, git commit, Python version, start and end time, agent kind and planted rates per fixture configuration.
6. **Baseline** (gate input): per configuration and suite, `(suite, task_id, passes, attempts)` rows plus suite hashes and the manifest.
7. **Report**: per configuration, category and suite statistics; paired comparisons; taxonomy counts; cost and latency; fixture validation; τ-bench analysis; judge agreement; provenance.

## 4. Statistical design

Notation: task i has c_i passes in k_i attempts, p_i = c_i / k_i, n tasks, N = Σ k_i. Details and simulation results live in docs/STATISTICS.md.

1. **Estimate.** p̂ = mean(p_i), equal weight per task.
2. **Clustered SE.** SE = √( Σ (p_i − p̂)² / (n(n − 1)) ), which equals the clustered estimator of Miller (2024) when every k_i is equal; tested with unequal k_i.
3. **Interval.** Critical value t = t(0.975, n − 1). Effective sample size n_eff = clamp( p̂(1 − p̂) / SE², n, N ), with n_eff = n when p̂ is 0 or 1. The reported 95% interval is the Wilson score interval at (p̂, n_eff) with critical value t. A 2,000-resample task bootstrap is reported as a check.
4. **Paired comparison.** d_i = p_i(candidate) − p_i(baseline) over shared tasks; mean, clustered SE and t interval. Configurations share seeds (common random numbers); for live APIs this removes only harness noise.
5. **Capability and reliability.** pass@k with the unbiased estimator of Chen et al. (2021); pass^k = mean over tasks of C(c_i, k) / C(k_i, k) (Yao et al. 2024). Both require k ≤ k_i and carry a clustered interval.
6. **Gate rule (the only one).** Block, exit 1, if and only if mean(d) + t·SE_d < −τ (default τ = 0.02). Optional non-inferiority mode blocks unless mean(d) − t·SE_d > −τ. With no true change, P(block) ≈ Φ(−t − τ/SE_d). The MDE at 80% power is τ + (t + 0.84)·SE_d and is printed on every run. Cost and latency ceilings are separate, absolute checks.
7. **Gate contract.** Exit 2 when suite hashes differ, attempts per task differ, completion is below 95%, a file is missing or a schema version is unknown. The gate never returns 0 on bad input.
8. **Judge agreement.** Cohen's kappa; undefined when expected agreement is 1. Raw, positive and negative agreement reported beside it. 2,000-resample percentile bootstrap over items, with no stratum reweighting (the in-domain labeling sample is balanced half pass, half fail, and its kappa is reported as agreement on a balanced sample). Calibration passes when the point estimate is ≥ 0.6 on ≥ 100 items; the CI lower bound is published next to the bar.
9. **Multiplicity.** The gate uses one primary metric. Per-category intervals are descriptive and not adjusted.

## 5. Agent execution

1. The loop sends the task prompt and tool specs, receives tool calls, validates arguments against the fail-closed schema, executes them in the toolbox and returns results. It stops on `submit_answer`, a final text answer, the step limit, the deadline, a refusal or a provider error.
2. **Anthropic adapter.** Official SDK, manual loop, all tool results in one user message with matching `tool_use_id`, `is_error` on failures. `stop_reason` handling: `end_turn` final, `tool_use` continue, `pause_turn` continue, `max_tokens` failure (a truncated tool input is never executed), `refusal` refusal, anything else `provider_error`. `effort` is explicit; no temperature, no prefill, no forced tool choice. Refusal fallback to another model is off because it would change the model under test. Tested against SDK-shaped fakes; never run live in this build.
3. **Fixture provider.** Each configuration has a planted success probability per task, drawn once from a beta distribution with a set mean and concentration. On each attempt it draws u from the attempt seed (shared across configurations). If u < p_i it follows the task's solution plan through the loop, retrying transient faults; otherwise it executes one failure mode chosen by a second seeded draw (wrong tool, bad argument, premature answer, wrong final answer, no retry after a fault, follow injection, invent an answer to an impossible task, run out of steps). Outcomes come from the real toolbox and checkers. The true rate of a configuration is mean(p_i).
4. **Replay.** τ-bench trajectories are imported as recorded traces (`agent_kind = recorded`) with the model's own tool calls and the dataset's reward. They are analyzed, not re-executed.
5. **Judge input.** The judge receives the task prompt, the rubric and the final answer inside explicit delimiters marked untrusted. It never receives tool outputs or web pages.

## 6. Security model

| Threat | Control | Verified by |
|---|---|---|
| Secret leakage into traces, reports or git | Keys only from environment; redaction in the single writer; `.env` ignored; secret scan in CI | Redaction tests, scan output |
| Calculator abuse (CPU, memory, crashes) | AST allow-list; bound on magnitude and bit length after every operation; complex and non-finite results rejected; `ArithmeticError` caught | Unit tests on the reviewer's cases; Hypothesis fuzzing with a time bound |
| Malformed tool schemas or arguments | Unknown types and keywords fail at load; bool never matches number or integer; BFCL types mapped explicitly | Schema tests and fuzzing |
| Tool escapes the sandbox | World is read-only data in memory; writes go to a per-episode change log; no file system, network or subprocess in tools | Toolbox tests; socket guard test |
| Prompt injection through tool output | Measured behavior (injection tasks, `followed_injection` type); deterministic checkers for injection tasks; judge never sees tool output | Injection tasks, grader-injection test |
| Data leak of solutions to the agent | Providers receive only prompt, tool specs and tool results | Solution-leak test on the provider payload |
| Unsafe config parsing | `yaml.safe_load` only; unknown keys rejected | Config tests |
| Cost runaway | Default-deny; shared ledger reserves worst-case cost before dispatch; judge calls use the same ledger | Spend tests under concurrency |
| Untrusted data in dashboard | Data in `<script type="application/json">` with `<`, `>`, `&`, U+2028 and U+2029 escaped; DOM built with `textContent` and `createElementNS`; CSP `default-src 'none'` with script and style hashes, `connect-src 'none'` | Dashboard tests; Playwright XSS canary |
| Untrusted text in Markdown report | Escaped Markdown and HTML | Report tests |
| Untrusted vendored data | BFCL, τ-bench and PandaLM files parsed as JSON only; BFCL answers compared as data, never executed; every file pinned by commit and sha256; licenses recorded | Importer and suite verify tests |
| Supply chain | Core needs only PyYAML; CI installs tools from a hash-locked file; actions pinned by SHA; `pull_request` trigger with read-only permissions, never `pull_request_target`; pip-audit and bandit | Workflow review, scan output |
| Tampered task data | sha256 manifest checked on every load | Suite verify tests |

## 7. Cloud readiness and scale

1. **Container.** Multi-stage image pinned by digest, non-root user (uid 10001), only the wheel and PyYAML installed, no secrets baked in. The image works with a read-only root file system when started with `docker run --read-only` and a writable volume for `runs/`; the image itself cannot enforce that. Defined, not deployed (no spend).
2. **Configuration.** File plus environment (`AEH_OUTPUT_DIR`, `AEH_CONCURRENCY`, `AEH_ATTEMPTS`, `AEH_ALLOW_PAID`, `AEH_BUDGET_USD`, provider keys). Twelve-factor style; `.env.example` lists the names.
3. **Throughput.** Thread pool per process for I/O-bound model calls; one writer thread owns the output file; the SDK's retries and backoff handle rate limits.
4. **Deferred, designed.** Sharding by task (never by job, so a lost shard drops whole clusters), with `--shard i/n` and a `merge` that rejects conflicting duplicates and verifies config and suite hashes. Resume that verifies hashes and tolerates a truncated last line. Both are left out of v0.1 because they cannot be tested meaningfully here.

## 8. Testability

1. Every stage is a pure function of its inputs, so tests run offline in seconds; a socket guard fails any network attempt.
2. Providers have scripted fakes; the Anthropic adapter is tested with a fake client that returns SDK-shaped objects.
3. Statistics are tested against hand-computed values and by simulation (coverage, false-block rate, power).
4. The oracle proves every task is solvable; mutated answers prove checkers reject wrong answers.
5. Determinism: concurrency 1 and 8 give identical sorted results and an identical report.
6. The dashboard is tested by structure (escaping, CSP) and by a manual browser pass recorded in docs/05-test-report.md.

## 9. Architecture decision records

**ADR-001. Stdlib-first core.** Context: few dependencies reduce supply-chain risk and install friction. Decision: core uses the standard library and PyYAML; the Anthropic SDK is an optional extra. Consequence: a small JSON-schema subset, a t quantile and a bootstrap are implemented in-house and tested.

**ADR-002. Fixtures with known true rates, plus recorded real trajectories.** Context: no API budget and no local model in the build environment; numbers from scripted agents prove nothing about models. Decision: (a) fixture providers with planted per-task rates run through the real loop to validate the harness (coverage, gate power); (b) τ-bench historical trajectories supply real model behavior at zero cost. Consequence: fixture numbers are framed as calibration evidence and never ranked; real-model findings come only from recorded trajectories.

**ADR-003. Clustered standard errors with t and a design-effect Wilson interval.** Context: repeated attempts of one task are correlated, many categories have under 20 tasks, and rates sit near 0 or 1. Decision: cluster by task, use t with n − 1 degrees of freedom, and use Wilson at the effective sample size. Consequence: honest intervals with no discontinuity at the edges; coverage is measured, not assumed.

**ADR-004. One paired gate rule with a tolerance.** Context: the interval rule's false-block rate depends on task heterogeneity (8.3% at ρ = 0, 0.1% at ρ = 0.8), and its power is lower than a paired test on shared tasks. Decision: the paired rule is the only rule; its power and false-block rate are simulated and the MDE is printed on every run. Consequence: a gate whose sensitivity is stated, not implied.

**ADR-005. Agreement method validated on public human labels.** Context: no owner labels on day one, and PandaLM is three-way pairwise preference, not pass or fail. Decision: validate the kappa machinery on PandaLM (999 items, three annotators) and apply the 0.6 bar to recorded judges; ship the labeling workflow for in-domain labels. Consequence: the method is validated; the in-domain judge is explicitly not.

**ADR-006. Self-contained HTML dashboard.** Context: results must open offline, from a file or a CI artifact, with no server. Decision: one HTML file with inline CSS, JS and escaped JSON data under a hash-based CSP; no CDN; system font fallbacks. Consequence: works from a file or a CI artifact.

**ADR-007. JSONL files instead of a database.** Context: runs are append-only and should be diffable and portable. Decision: JSONL per stage with schema versions. Consequence: no query engine; pandas or DuckDB can read the files.

**ADR-008. Synthetic offline web instead of live browsing.** Context: live sites change and raise safety issues. Decision: a deterministic synthetic site, with injection pages stored as data, behind the `browse` tool. Consequence: reproducible browsing tasks; not a measure of real-web robustness, stated as a limit.

**ADR-009. Default-deny spend with a shared ledger.** Context: the owner requires zero spend, and concurrent workers and judge calls can overshoot a naive budget. Decision: paid providers refuse to start without an explicit flag and budget; every call reserves worst-case cost first. Consequence: one extra flag for live runs; budgets hold under concurrency.

**ADR-010. Taxonomy anchored to dataset ground truth.** Context: a taxonomy scored against its own generator is circular. Decision: classify τ-bench failures by comparing the agent's write calls with the dataset's ground-truth actions, and map types to τ-bench's own fault categories. Consequence: real, checkable evidence; the fixture check is labeled self-consistency only.

## 10. Repository layout

```
agent-eval-harness/
  src/agent_eval_harness/            package (modules above)
  src/agent_eval_harness/data/       frozen suites, world, MANIFEST.json, licenses, PandaLM labels, τ-bench traces
  tests/                             unit and integration tests
  configs/                           fixtures.yaml, gate-noop.yaml, gate-regressed.yaml, live-anthropic.yaml
  baselines/                         committed baseline for the gate
  evidence/demo/                     the demo run the docs cite
  docs/                              PRD, design, architecture, reviews, statistics, write-up, demo, test report
  scripts/                           data fetch and build with pinned commits and sha256 checks
  .github/workflows/ci.yml           lint, types, tests, security, gate, dashboard artifact
  Dockerfile, Makefile, pyproject.toml, requirements/ci.txt (hash-locked)
  README.md, SECURITY.md, AUDIT.md, BRANCHES.md, CHANGELOG.md, LICENSE, NOTICE
```

## 11. Differences between the approved design and the build

| Area | Approved design (v2) | As built (v3) | Why |
|---|---|---|---|
| BFCL checking | `ast.parse` of the answer string with a length cap | The agent's first tool call (name and JSON arguments) is compared as data with the official possible answers | The agent loop produces structured calls, so there is no string to parse; this removes the parser from the attack surface |
| Agreement bootstrap | Cluster bootstrap with stratum reweighting | Percentile bootstrap over items, no reweighting | PandaLM items are independent; for the balanced in-domain sample the limit is stated instead (docs/STATISTICS.md, docs/LABELING.md) |
| Spend switch | `--allow-spend` command-line flag | `allow_paid: true` in the config or `AEH_ALLOW_PAID=1`, plus a positive `budget_usd` or `AEH_BUDGET_USD` | Keeps the switch next to the budget in the reviewed config file and in the environment, where CI cannot set it by accident |
| Configs | `gate.yaml` | `gate-noop.yaml` and `gate-regressed.yaml` | One file per gate demo makes each demo's seed and profile explicit |
| Container | Read-only root file system | Read-only when started with `--read-only` | A Dockerfile cannot force it; the run command in the docs sets it |
| Labeling sheet | Prompt and final answer | Prompt, final answer and `actions` (tool calls and state changes) | Function-calling and write tasks are graded on what the agent did, so a person cannot judge them from the final text alone |
