# Audit: Agent Eval Harness v0.1.0

| Field | Value |
|---|---|
| Date | 2026-12-07 |
| Scope | Every acceptance criterion in the PRD, the phase trail, the evidence behind each number, the data licenses and every cited source |
| Code audited | Commit `6aed9f1` for `src/`, `tests/` and `pyproject.toml`; later commits do not change `src/`, `tests/` or `pyproject.toml` |
| Commit IDs | Original IDs from before the 2026-12-07 history rewrite; [BRANCHES.md](BRANCHES.md#history-rewrite) maps them to the published commits |
| Spend | 0 USD. No API key was present and no paid call was made |
| Visibility | Private through the build and this audit, checked before every push; the last check is in [repo-visibility.txt](evidence/checks/repo-visibility.txt). The owner later decided to publish the repository after a secret scan of the full history ([pre-release-secret-scan.md](evidence/checks/pre-release-secret-scan.md)) |

## 1. Result

1. **11 of 14 acceptance criteria are met in full.**
2. **2 are met locally but not yet in CI** (AC-07 and AC-11). The workflow exists, but GitHub did not start its jobs while the repository was private (an account-level setting, not a workflow error). The same checks ran locally and their outputs are committed.
3. **1 is partly met** (AC-05). The kappa method is validated on 999 real human-labeled items and reproduces the published human agreement. Both recorded LLM judges fail the 0.6 bar. A judge for this project's own suites is **not** validated, because that needs at least 100 human labels, which do not exist yet. The labeling workflow for them is built and tested. Two different models have since labeled the 120-item blind sample as reference labels: on the 119 items where they agree with each other they match the harness on every item (kappa 1.0), and the owner's label for the one item they disagree on matches it too. These are model labels plus one item decided on human review, not 100 human labels, so AC-05 stays partly met ([LABELING.md](docs/LABELING.md#model-reference-labels)).
4. No result, label or source in this repository is made up. Simulated agents are labeled as simulated everywhere their numbers appear.

## 2. Phase trail

The work followed the order product, design, architecture, build, test. Every phase left a document, and each document was committed before the next phase's work.

| # | Phase | Documents | First commit |
|---|---|---|---|
| 1 | Product | [01-prd.md](docs/01-prd.md) (problem, users, scope, 14 acceptance criteria), [epics-and-stories.md](docs/epics-and-stories.md) | `da81f25`, 06:35 UTC |
| 2 | Design | [02-design.md](docs/02-design.md) (Motion Lab Race Telemetry tokens, layout, states, accessibility, security rules, manual test plan) | `da81f25` |
| 3 | Architecture | [03-architecture.md](docs/03-architecture.md) (modules, data flow, statistics, threat model), [design review](docs/design-review.md) (findings and the change made for each) | `da81f25` |
| 4 | Build | The package, its tests and [CHANGELOG.md](CHANGELOG.md). There is no separate 04 document: the code is the record | `3e5c3cf`, 08:11 UTC |
| 4a | Method and communication | [STATISTICS.md](docs/STATISTICS.md), [LABELING.md](docs/LABELING.md), [WRITEUP.md](docs/WRITEUP.md), [DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) | `cf3aa88`, 08:27 UTC |
| 5 | Test | [05-test-report.md](docs/05-test-report.md): 21 automated checks, 39 hands-on browser checks with screenshots, defects found and fixed | `f2cbd60` onward |
| 6 | Audit | This file | This commit |

Branch history and merge status are in [BRANCHES.md](BRANCHES.md).

## 3. Acceptance criteria

Each line names the evidence file and the command that regenerates it. Paths under `evidence/checks/` are written by `scripts/collect_evidence.sh`; each file starts with the command, the commit and the time, and ends with the exit code. Paths under `evidence/demo/` are written by `agent-eval demo --out evidence/demo --reps 1000`.

| AC | Criterion (short) | Status | What the evidence shows | Evidence |
|---|---|---|---|---|
| AC-01 | ≥ 50 tasks, public or synthetic, checksummed | **Met** | 76 tasks: 40 from BFCL v4 (Apache-2.0) and 36 synthetic. Every file matches its sha256 | [suites-list](evidence/checks/suites-list.txt), [suites-verify](evidence/checks/suites-verify.txt), [MANIFEST.json](src/agent_eval_harness/data/MANIFEST.json) |
| AC-02 | ≥ 3 agent configurations on the same tasks | **Met** | Three configurations (reliable, brittle, gullible) on all 76 tasks. They are **simulated agents** with planted success rates, run through the real loop, tools and checkers. Two real models (gpt-4o, Claude 3.5 Sonnet) are analyzed from recorded τ-bench trajectories | [manifest.json](evidence/demo/fixtures/manifest.json), [report.md](evidence/demo/fixtures/report.md) |
| AC-03 | Every task run 5 times per configuration | **Met** | 76 tasks × 3 configurations × 5 attempts = 1,140 attempts. The recorded τ-bench runs keep the authors' own trial counts (4 for gpt-4o, 8 for Claude 3.5 Sonnet); they were not re-run | [results.jsonl](evidence/demo/fixtures/results.jsonl), [report.json](evidence/demo/fixtures/report.json) |
| AC-04 | Pass rate with 95% CI, coverage measured | **Met** | Task-clustered intervals for every configuration and suite. All 6 contain the planted rate. Over a seeded grid the interval covers the truth 92.4% to 98.7% of the time; a naive Wilson interval covers 84.1% to 89.6% | [report.md](evidence/demo/fixtures/report.md), [simulation.json](evidence/demo/simulation.json), [STATISTICS.md](docs/STATISTICS.md) |
| AC-05 | Kappa ≥ 0.6 on ≥ 100 human labels | **Partly met** | On the PandaLM test set (999 items, 3 annotators) the human pairs give kappa 0.852, 0.879 and 0.862, matching the published 0.85, 0.88 and 0.86. GPT-3.5 scores 0.476 and PandaLM-7B 0.435 against the human majority, so both fail the bar. No in-domain judge is claimed as valid | [report.md](evidence/demo/fixtures/report.md), `tests/test_agreement.py`, [LABELING.md](docs/LABELING.md) |
| AC-06 | Failure taxonomy from real traces, with counts | **Met** | On the real τ-bench trajectories, 797 failed attempts are classified. The top type is a write with wrong arguments (317, 40%), then no required write (168) and an unneeded write (132). Simulated runs get their own taxonomy, labeled simulated | [report.json](evidence/demo/fixtures/report.json) (`taubench`), [report.md](evidence/demo/fixtures/report.md), `tests/test_taxonomy.py`, `tests/test_taubench.py` |
| AC-07 | CI gate blocks a planted regression, passes a no-op | **Met locally; CI run not observed** | A no-op change on a new seed passes (exit 0). A planted regression blocks on both suites (exit 1; −8.0 and −10.6 points, intervals below the −2 point tolerance). With shared seeds the gate blocks a true 10-point drop 98.6% of the time and a zero drop 0.0%. The CI step exists but GitHub did not start the jobs | [gate-noop-committed](evidence/checks/gate-noop-committed.txt), [gate-regressed-committed](evidence/checks/gate-regressed-committed.txt), [gate-noop.decision.json](evidence/demo/gate-noop.decision.json), [gate-regressed.decision.json](evidence/demo/gate-regressed.decision.json), [ci.yml](.github/workflows/ci.yml), `tests/test_gate.py` |
| AC-08 | Cost and latency per task, with basis labels | **Met** | Cost per attempt, cost per success, latency p50 and p95 for every configuration and suite. Cost is labeled **projected** (tokens × the published price table); fixture latency is labeled **simulated** | [report.md](evidence/demo/fixtures/report.md), [pricing.json](src/agent_eval_harness/data/pricing.json), `tests/test_pricing.py` |
| AC-09 | Dashboard | **Met** | Self-contained HTML file. 39 of 39 browser checks pass at 1440, 768, 390 and 360 px, with screenshots | [dashboard.html](evidence/demo/dashboard.html), [05-test-report.md](docs/05-test-report.md), [browser-check.json](docs/test-evidence/browser/browser-check.json) |
| AC-10 | Installable package with a CLI | **Met** | A clean virtual environment installs the package; `agent-eval --version`, `--help` and `gate --help` run | [clean-install](evidence/checks/clean-install.txt), [pip-install](evidence/checks/pip-install.txt), [cli-version](evidence/checks/cli-version.txt), [cli-help](evidence/checks/cli-help.txt), [cli-gate-help](evidence/checks/cli-gate-help.txt) |
| AC-11 | Tests and CI | **Met locally; CI run not observed** | 821 tests pass on Python 3.12 and on 3.11; 99.21% line coverage (floor 85%); ruff, ruff format and mypy strict are clean. The workflow runs the same steps | [pytest-py312](evidence/checks/pytest-py312.txt), [pytest-py311](evidence/checks/pytest-py311.txt), [coverage](evidence/checks/coverage.txt), [ruff-lint](evidence/checks/ruff-lint.txt), [ruff-format](evidence/checks/ruff-format.txt), [mypy-strict](evidence/checks/mypy-strict.txt), [ci.yml](.github/workflows/ci.yml) |
| AC-12 | Security controls | **Met** | bandit reports no high-severity issue; pip-audit finds no known vulnerability; the secret scan finds nothing. Controls and their tests are listed in [SECURITY.md](SECURITY.md). The browser test renders a hostile-strings report and no script runs | [bandit](evidence/checks/bandit.txt), [pip-audit](evidence/checks/pip-audit.txt), [secret-scan](evidence/checks/secret-scan.txt), [colour-contrast](evidence/checks/colour-contrast.txt), [SECURITY.md](SECURITY.md) |
| AC-13 | Two-page write-up and 3-minute demo script | **Met** | Both documents exist and cite only numbers from the evidence run | [WRITEUP.md](docs/WRITEUP.md), [DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) |
| AC-14 | Zero spend, nothing public during the build | **Met** | No API key was present; live configs need `allow_paid`, a positive budget and a key, and a spend ledger reserves worst-case cost before each call. The repository was private through the build and was checked before every push. Nothing was published during the build | `tests/test_runner.py`, `tests/conftest.py` (network blocked in tests), [live-anthropic.yaml](configs/live-anthropic.yaml), [repo-visibility.txt](evidence/checks/repo-visibility.txt) |

## 4. How the numbers stay honest

1. **One source for every number.** README, WRITEUP, DEMO_SCRIPT and the dashboard quote [report.json](evidence/demo/fixtures/report.json) and [report.md](evidence/demo/fixtures/report.md). The browser test checks three of those numbers on the page against `report.json` (test report, checks 32 to 34).
2. **Labels travel with the number.** Every simulated number is labeled simulated in the report, the dashboard and the README; every cost is labeled projected.
3. **Known truth first.** The simulated agents have planted rates, so the intervals and the gate are checked against a truth that is known before anyone reads a real result.
4. **Pinned inputs.** Every external file is pinned to a commit and a sha256. A run records the hash of every suite it used, and the gate refuses to compare runs whose suite hashes differ.
5. **Reproducible outputs.** The demo is seeded. Re-running it at a new commit changed only times and the commit field.
6. **Evidence headers.** Each check file records the exact command, the commit, the count of uncommitted source changes (0 in every file), the time and the exit code against the expected exit code.

## 5. Data and licenses

| Data | Source, pinned | License | Used for |
|---|---|---|---|
| BFCL v4 `simple_python`, every 10th item | `ShishirPatil/gorilla` at `6ea57973c7a6097fd7c5915698c54c17c5b1b6c8` | Apache-2.0 | The `bfcl` suite (40 tasks) |
| τ-bench historical trajectories (gpt-4o and Claude 3.5 Sonnet, airline and retail) | `sierra-research/tau-bench` at `59a200c6d575d595120f1cb70fea53cef0632f6b` | MIT | Real-model statistics and the failure taxonomy |
| PandaLM test set and two recorded judges | `WeOpenML/PandaLM` at `3871806e72b4832f815ecafd24d3503c73403f48` | Apache-2.0 (the repository's code and data; the model weights are under the LLaMA license and are not used) | Judge agreement |
| `ops` suite, world and offline site | Written for this repository | MIT | The `ops` suite (36 tasks) |
| Price table | Anthropic pricing page, retrieved 2026-12-07 | Not redistributed beyond the prices | Projected cost |

Every file, its upstream URL, its sha256 and, for downloaded files, the upstream file's sha256 are in [MANIFEST.json](src/agent_eval_harness/data/MANIFEST.json). Attribution is in [NOTICE](NOTICE). Nothing comes from any employer's code, data or systems.

## 6. Known limits

| Limit | Effect | What would close it |
|---|---|---|
| No live model was run | Real model behavior comes only from 2024 τ-bench trajectories | Run `configs/live-anthropic.yaml` with a budget, or a local model |
| In-domain judge not validated | The judge is not claimed valid for these suites. Model reference labels exist for the 120-item sample ([labels/](labels/)), with the one disagreement decided on human review, but they are not 100 human labels | 100+ human labels through `agent-eval label sample` and `import` ([LABELING.md](docs/LABELING.md)) |
| PandaLM's human agreement is on a filtered set | The PandaLM authors removed items with large annotator disagreement (about 2.5K down to about 1K) to keep agreement near 0.85, so the human baseline is optimistic | Stated here and in [STATISTICS.md](docs/STATISTICS.md); the judge bar is applied to the same items |
| GitHub Actions did not start on the first run | The first run on `125929c` (run 47912284113, attempt 1) was refused while the repository was private: the account's billing or spending limit blocked every job | Closed: attempt 2 of that run, started after the repository was made public, passed all six jobs on `125929c`. Nothing in the workflow was changed |
| Docker image not built during the audit | The image was unverified at audit time | Closed in CI: the `docker` job of run 47912284113 (attempt 2) built and ran the image for `linux/amd64` and `linux/arm64` and passed. Locally: `docker build -t agent-eval-harness .` |
| Red and green status pair fails colour-vision separation | Some readers cannot tell PASS and BLOCK apart by colour | Already mitigated: icon, word and a "Blocked" column on every verdict |
| Cost is projected and fixture latency is simulated | Not a real bill or real latency | A paid run would record billed usage |

## Sources

Every source cited in the docs was opened on **2026-12-07** and checked against the claim it supports.

| # | Source | Identifier | What was checked | Cited for |
|---|---|---|---|---|
| 1 | Miller, E. (2024). Adding Error Bars to Evals: A Statistical Approach to Language Model Evaluations | [arXiv:2411.00640](https://arxiv.org/abs/2411.00640), submitted 2024-11-01 | Author and date; the paper recommends clustered standard errors when questions come in groups and paired differences when comparing two models on the same questions | Clustered intervals, paired gate |
| 2 | Chen, M., et al. (2021). Evaluating Large Language Models Trained on Code | [arXiv:2107.03374](https://arxiv.org/abs/2107.03374), submitted 2021-07-07, 58 authors | Date, author count; the unbiased pass@k estimator from n samples | pass@k |
| 3 | Yao, S., Shinn, N., Razavi, P., and Narasimhan, K. (2024). τ-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains | [arXiv:2406.12045](https://arxiv.org/abs/2406.12045), submitted 2024-06-17 | Authors and date; the paper defines pass^k, the chance that all k trials succeed | pass^k, the τ-bench data |
| 4 | Wilson, E. B. (1927). Probable inference, the law of succession, and statistical inference. JASA 22(158), 209 to 212 | [doi:10.2307/2276774](https://doi.org/10.2307/2276774) | Title, journal, volume, issue and pages against the DOI record | Wilson score interval |
| 5 | Cohen, J. (1960). A coefficient of agreement for nominal scales. Educational and Psychological Measurement 20(1), 37 to 46 | [doi:10.1177/001316446002000104](https://doi.org/10.1177/001316446002000104) | Title, journal, volume, issue and pages against the DOI record | Cohen's kappa |
| 6 | Landis, J. R., and Koch, G. G. (1977). The measurement of observer agreement for categorical data. Biometrics 33(1), 159 to 174 | [PMID 843571](https://pubmed.ncbi.nlm.nih.gov/843571/) | Title, journal, volume, issue and pages against the PubMed record | Kappa labels ("moderate", "almost perfect") |
| 7 | Wang, Y., et al. (2023). PandaLM: An Automatic Evaluation Benchmark for LLM Instruction Tuning Optimization | [arXiv:2306.05087](https://arxiv.org/abs/2306.05087), submitted 2023-06-08, 13 authors | Date, author count, test set description | PandaLM data |
| 8 | PandaLM README | [README at `3871806e`](https://github.com/WeOpenML/PandaLM/blob/3871806e72b4832f815ecafd24d3503c73403f48/README.md), sha256 `117e1d0d8b59a4fe2b33fed6f02ff153c56bec74e2e85d43ff4f175bfc4cb533` | Pairwise annotator kappas 0.85, 0.88 and 0.86; about 1K filtered items from 2.5K; three independent annotators | The human agreement this project reproduces |
| 9 | Kish, L. (1965). Survey Sampling. Wiley | Book, not consulted directly | The design effect and effective sample size, confirmed through the Wikipedia article "Design effect", which cites Kish (1965) | n_eff in the clustered interval |
| 10 | τ-bench repository | [sierra-research/tau-bench at `59a200c`](https://github.com/sierra-research/tau-bench/tree/59a200c6d575d595120f1cb70fea53cef0632f6b) | Commit exists; MIT license; trajectory files match the pinned sha256 | Real-model trajectories |
| 11 | gorilla repository (BFCL) | [ShishirPatil/gorilla at `6ea5797`](https://github.com/ShishirPatil/gorilla/tree/6ea57973c7a6097fd7c5915698c54c17c5b1b6c8) | Commit exists; Apache-2.0 license; data files match the pinned sha256 | The `bfcl` suite |
| 12 | PandaLM repository | [WeOpenML/PandaLM at `3871806e`](https://github.com/WeOpenML/PandaLM/tree/3871806e72b4832f815ecafd24d3503c73403f48) | Commit exists; Apache-2.0 license; data files match the pinned sha256 | Judge agreement data |
| 13 | Anthropic pricing page | [platform.claude.com/docs/en/about-claude/pricing](https://platform.claude.com/docs/en/about-claude/pricing), retrieved 2026-12-07 | Input and output prices per million tokens for every model in `pricing.json` | Projected cost |
