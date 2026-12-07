# Design review

Date: 2026-12-07. Before any code was written, the plan went through two structured reviews: a product and scope review of the PRD, epics and design, and an engineering review of the architecture, statistics and security model. The first returned "ship with changes", the second "approve with changes".

Every finding below is accepted, accepted with a modification, or deferred with a reason; none was dropped. "Where" names the section of the revised documents that carries the change, and "Proof" names the test or artifact that shows it was done.

## Product and scope findings

| # | Finding | Decision | Where | Proof |
|---|---|---|---|---|
| A1 | Simulated agents are fixtures, not findings; never a race | Accepted. Renamed to fixtures with known true rates; report planted vs estimated rate, coverage, gate power; dashboard framed as calibration telemetry | PRD §2, G1, G4, §9; Arch §5.3, ADR-002; Epics E2-S3, E9-S2; Design §2 | `tests/test_providers.py`, docs/STATISTICS.md |
| A2 | Taxonomy accuracy on own generator is circular | Accepted. Primary taxonomy evidence moved to real τ-bench traces against dataset ground truth; fixture agreement labeled self-consistency | PRD §9; Arch ADR-010; Epics E6-S1, E6-S2 | `tests/test_taxonomy.py`, report section "Real trajectories" |
| A3 | No real model evidence | Accepted. τ-bench historical trajectories (MIT, commit 59a200c6) imported with checksums; BFCL publishes no per-item model outputs at the pinned commit, so only τ-bench is replayed | PRD §5 item 3, FR-12, G7; Arch §5.4; Epics E2-S4 | `tests/test_taubench.py`, AUDIT.md sources |
| A4 | Three different gate rules across docs | Accepted. One paired rule with tolerance; MDE published and printed | PRD FR-13, AC-07; Arch §4.6, ADR-004; Epics E7-S1 | `tests/test_gate.py`, docs/STATISTICS.md |
| A5 | AC-05 can be read as "our judge passed" | Accepted. Reworded to "method validated, in-domain judge not measured" | PRD G2, AC-05, §8.5; Arch §4.8, ADR-005; Epics E5-S3 | AUDIT.md AC-05 row |
| A6 | Publish a deferred list | Accepted | PRD §5 "Deferred"; Arch §7.4 | This file, PRD |
| A7 | Cut synthetic world to catalog, orders, injection website | Accepted. Files and calendar removed | PRD §5 item 1 | `src/agent_eval_harness/data/ops/` |
| A8 | Defer sharding, resume, OpenAI-compatible adapter, Dependabot, 3.10 to 3.13 matrix | Accepted. CI tests 3.11 and 3.12. Hash-locked CI tool file kept because the engineering review asked for it and it is cheap | PRD §5 "Deferred", NFR-04, NFR-05 | `.github/workflows/ci.yml`, `requirements/ci.txt` |
| A9 | 360 px vs 390 px inconsistency | Accepted. Dashboard tested at 360, 390 and 1440 px | PRD NFR-08; Epics E9-S2; Design §8 | docs/05-test-report.md |
| A10 | README "What is real, what is simulated" table before any number; basis labels in charts; adapter "never run live" | Accepted | Epics E11-S1; Design §5; Arch §5.2 | README.md, dashboard |
| A11 | Recompute every published number from raw files | Accepted. PandaLM kappas and τ-bench rates computed from the raw files at pinned commits | Epics E2-S4, E5-S3 | `tests/test_agreement.py`, `tests/test_taubench.py` |
| A12 | Write-up order and demo script | Accepted as given | docs/WRITEUP.md, docs/DEMO_SCRIPT.md | Files |

## Engineering findings

| # | Finding | Decision | Where | Proof |
|---|---|---|---|---|
| E1 | Gate data contract and outcome mapping undefined (blocker) | Accepted. Baseline stores per-task counts and suite hashes; exit 2 on contract errors; outcome mapping defined | Arch §3.4, §3.6, §4.7; Epics E3-S4, E7-S1 | `tests/test_gate.py` |
| E2 | Calculator unsafe (16.8 s power tower, complex, overflow, NaN) | Accepted. Bounds after every operation, reject complex and non-finite, catch `ArithmeticError` | Arch §2, §6 | `tests/test_safe_math.py` (the review's cases plus Hypothesis) |
| E3 | Schema validator fails open; BFCL types; bool passes enum [1]; dotted names | Accepted | Arch §2, §6; Epics E1-S2, E10-S2 | `tests/test_schema.py`, `tests/test_suites.py` |
| E4 | LLM judge is an injection target | Accepted. Judge sees task, rubric and delimited final answer only; injection tasks use deterministic checkers | Arch §5.5, §6; Epics E5-S1 | `tests/test_judge.py` grader-injection test |
| E5 | No-op on the same seed proves nothing; publish MDE | Accepted. No-op candidate runs on a different base seed | Arch §4.6; Epics E7-S1 | CI gate step, docs/STATISTICS.md |
| E6 | Spend guard leaks under concurrency and judge calls | Accepted. One shared ledger with worst-case reservation, judge included. Shard budget split deferred with sharding | Arch §6, ADR-009; Epics E3-S3 | `tests/test_runner.py` |
| E7 | Reference agents bypass the loop | Accepted. Fixtures are a `Provider` | Arch §2, §5.3 | `tests/test_providers.py` |
| E8 | Spike drift in `types.py` | Accepted. Key includes suite; schema version, cost basis, latency basis, agent kind added; event names fixed; no default status; cache-write tokens added | Arch §3.2 | `tests/test_types.py` |
| E9 | Resume and merge integrity | Deferred with resume and sharding; integrity rules recorded in the design | Arch §7.4 | PRD §5 "Deferred" |
| E10 | Fault draws decouple across configurations | Accepted. Keyed with `hashlib` on (seed, tool, canonical args, call index) | Arch §2 `toolbox`; Epics E3-S2 | `tests/test_toolbox.py` |
| E11 | Config drift: coverage omits adapters, mypy not strict, S101 ignored in package, three gate rules | Accepted | `pyproject.toml`; Arch §4.6 | CI output |
| S1 | Unequal k, t with n − 1 df, design-effect Wilson | Accepted | Arch §4.2, §4.3 | `tests/test_stats.py` |
| S2 | Paired gate math, MDE, non-inferiority mode | Accepted | Arch §4.6 | `tests/test_gate.py`, docs/STATISTICS.md |
| S3 | Justify paired rule by power, not false blocks | Accepted | Arch ADR-004 | docs/STATISTICS.md |
| S4 | Kappa undefined at p_e = 1; raw, positive and negative agreement; cluster bootstrap; reweight; CI lower bound vs 0.6 | Accepted | Arch §4.8 | `tests/test_agreement.py` |
| S5 | pass@k needs k ≤ n and clustered CI; one primary gate metric | Accepted | Arch §4.5, §4.9 | `tests/test_stats.py` |
| X1 | Path check with normpath | Not applicable after A7: the file system tool was removed with the files domain, so no path is ever written. Recorded so the control is restored if a file tool returns | Arch §6 | `tests/test_toolbox.py` asserts no file tool exists |
| X2 | Dashboard JSON escaping, CSP with hashes, `textContent`, escape `report.md` | Accepted | Arch §6; Design §9 | `tests/test_dashboard.py`, `tests/test_report.py`, Playwright canary |
| X3 | Redaction at a single writer; no expected answer matches a redaction pattern | Accepted | Arch §6 | `tests/test_redact.py` |
| X4 | CI on `pull_request` with read-only permissions; hash-locked installs | Accepted | Arch §6 | `.github/workflows/ci.yml` |
| X5 | BFCL checker uses `ast.parse` with a length cap | Accepted, then superseded at build: calls are compared as data, so no parser runs (Arch §11) | Arch §2 `checkers`, §11 | `tests/test_checkers.py` |
| X6 | Check data licenses | Accepted. BFCL Apache 2.0, PandaLM Apache 2.0, τ-bench MIT, recorded in NOTICE and next to the data | Arch §6 | NOTICE, AUDIT.md |
| X7 | Move injection payloads out of Python source | Accepted | Arch ADR-008; Epics E1-S3 | `src/agent_eval_harness/data/ops/site.jsonl` |
| T1 to T10 | Insisted tests | Accepted, except T6 (kill, resume, shard union), deferred with resume and sharding | Epics; tests/ | Test files named above, `tests/conftest.py` (network blocked), `tests/test_runner.py`, `tests/test_simulate.py`, `tests/test_anthropic_provider.py` |
| C1 to C4 | Cut pairwise judge mode, Kubernetes narrative, separate Wilson fallback, `openai_compat` | Accepted | PRD §5 "Deferred"; Arch §7 | n/a |
