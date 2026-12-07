# Changelog

All notable changes to this project are recorded here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-07

First release, built on branch `build/v1-harness`.

### Added

- Task suites, sha256-pinned: 40 Berkeley Function Calling Leaderboard v4 `simple_python` tasks and 36 synthetic multi-step tasks (catalog, orders, offline website with prompt injection, impossible requests, write actions, rubric answers).
- Provider-agnostic agent loop with step limit, deadline and fail-closed tool-argument validation; providers: fixture (planted success rates), scripted, and the official Anthropic SDK (opt-in, never run here).
- Runner with k attempts per task, common random numbers across configurations, seeded tool faults, concurrency with a single trace writer, redaction, and a shared spend ledger that reserves worst-case cost.
- Statistics: task-clustered standard errors, t critical values, design-effect Wilson interval, task bootstrap, paired differences, pass@k, pass^k, minimum detectable effect, and seeded coverage and gate-power simulations.
- Regression gate with exit codes 0, 1 and 2, a non-inferiority mode, cost and latency ceilings and a GitHub step summary.
- Judge agreement: Cohen's kappa with a bootstrap interval, validated on PandaLM human labels; LLM judge and offline rubric judge; blind human-labeling export and import with a tool-call `actions` column.
- Failure taxonomy with evidence for the synthetic suites, and a ground-truth-anchored taxonomy for τ-bench trajectories.
- τ-bench importer for the published gpt-4o and Claude 3.5 Sonnet trajectories.
- Cost and latency per task with basis labels; Anthropic price table with source and date.
- JSON and Markdown reports and a self-contained HTML dashboard (Race Telemetry style) under a strict Content Security Policy.
- CLI `agent-eval` with `suites`, `run`, `report`, `simulate`, `baseline`, `gate`, `dashboard`, `taubench`, `agreement`, `label` and `demo`.
- CI on Python 3.11 and 3.12: ruff lint and format, mypy strict, pytest with coverage, bandit, pip-audit, secret scan, a colour contrast check, package build and the gate demo; actions pinned by commit SHA and tools installed from a hash-locked file.
- Dockerfile (non-root, pinned base image), Makefile, `.env.example`.
- Evidence tooling: `scripts/collect_evidence.sh` records 21 checks with the command, commit, time and exit code; `scripts/browser_check.py` runs the design's manual test plan in a real browser (39 checks with screenshots); `scripts/check_contrast.py` checks text, chart marks and button borders against WCAG contrast (also in CI and `make security`).
- Documentation: PRD, epics and stories, design spec, architecture with two reviews, statistics, write-up, demo script, labeling guide, browser test report, audit.

### Fixed

Found by the hands-on browser test and the contrast check, before release:

- Bar chart labels on screens under 420 px wide were squeezed or overlapped the bars; labels now sit on their own line above each bar.
- Interval plot labels on phones could sit on an interval line; they now have a halo in the card colour.
- With unreadable report data the header still said it was loading and the "Show all tables" button did nothing; the header now says the data is unreadable and the button is hidden.
- Button borders had 1.9:1 contrast against the card; they now use the muted text colour at 5.6:1.
