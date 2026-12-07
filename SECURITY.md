# Security

This harness runs agents that call tools, reads third-party benchmark data and writes
reports that people open in a browser. Each of those is an attack surface. This page
lists what the project defends against, how, and where the evidence lives.

## Reporting a problem

Do not report a suspected vulnerability in a public issue. Report it privately from the
repository's **Security** tab (**Report a vulnerability**). If that option is not shown,
open an issue that asks for a private contact and leave out the details. Include the
version (`agent-eval --version` or the `generated_by` field of a report), the command you
ran and what you saw.

## Threat model and controls

| Threat | Control | Evidence |
|---|---|---|
| A test or a default run spends money | Live providers are off unless a config sets `allow_paid: true` **and** a positive `budget_usd`, and the API key is in the environment. A spend ledger reserves the worst-case cost of every attempt before it starts and refuses attempts that would exceed the budget. The only live config (`configs/live-anthropic.yaml`) ships with `budget_usd: 0` and `allow_paid: false`. | `src/agent_eval_harness/runner.py` (`SpendLedger`, `worst_case_cost`, `check_spend_allowed`), `tests/test_runner.py` |
| A test reaches the network | `tests/conftest.py` patches `socket.connect`, `create_connection` and `getaddrinfo` for every test, and removes `ANTHROPIC_API_KEY` from the environment. | `tests/conftest.py` |
| Secrets in code or history | No key is read except from the environment by the official SDK. `.env.example` holds names only. `.gitignore` excludes `.env`, run outputs and caches. CI runs a secret pattern scan. Before the repository was made public, the working tree and every commit were scanned for credentials and private data. | `.env.example`, `.gitignore`, `.github/workflows/ci.yml`, `evidence/checks/pre-release-secret-scan.md` |
| Prompt injection from tool output or task data | Tool results are returned to the model as data, never executed. The fixture suites plant injections in tool output and the taxonomy counts `followed_injection` as a failure type. The LLM judge wraps the answer under review in a tagged block, escapes `<` and `>` inside it and tells the judge to treat the block as data. | `src/agent_eval_harness/toolbox.py`, `src/agent_eval_harness/judge.py`, `tests/test_judge.py` |
| Code execution from model output | No checker calls `eval`, `exec`, `pickle` or a shell. BFCL answers are graded on the structured tool call the model made (function name and JSON arguments) against the benchmark's accepted values, so model text is never parsed as code. The calculator tool goes through `safe_math`, which walks an `ast` tree against an allowlist of numeric operators and caps exponent size. | `src/agent_eval_harness/checkers.py`, `src/agent_eval_harness/safe_math.py`, `tests/test_safe_math.py` |
| Cross-site scripting in the dashboard | The page is self-contained with a Content-Security-Policy of `default-src 'none'`. Script and style are allowed only by sha256 hash. Report data is embedded as JSON with `<`, `>`, `&`, U+2028 and U+2029 escaped, and the script builds the DOM with `textContent` and `createElementNS` only. A hostile-string report is rendered in the browser test to prove it. | `src/agent_eval_harness/dashboard.py`, `src/agent_eval_harness/web/app.js`, `tests/test_dashboard.py`, `docs/05-test-report.md` |
| Spreadsheet formula injection in label sheets | Cells that start with `=`, `+`, `-`, `@`, tab or carriage return are prefixed with `'`. | `src/agent_eval_harness/agreement.py`, `tests/test_agreement.py` |
| Secrets echoed into traces | Every trace passes through one writer that masks common API key shapes (Anthropic, OpenAI, GitHub, AWS, Google, Slack), bearer tokens and `api_key=` or `Authorization:` values before anything reaches disk. The harness never puts keys in traces on purpose; this catches a provider echoing a header in an error. | `src/agent_eval_harness/redact.py`, `tests/test_redact.py` |
| Tampered or drifting benchmark data | Every downloaded file is pinned to a commit and checked against a sha256 in `scripts/fetch_data.py`; the bundled extracts carry their own hashes and the suites record a content hash in every run manifest. The gate refuses to compare runs whose suite hashes differ. | `scripts/fetch_data.py`, `src/agent_eval_harness/gate.py` |
| Supply chain | One runtime dependency (PyYAML). The Anthropic SDK is an optional extra. CI installs from a hash-locked requirements file, pins every GitHub Action to a full commit SHA, runs with read-only permissions, and runs `pip-audit` and `bandit`. | `requirements/ci.txt`, `.github/workflows/ci.yml` |
| Leaking work data | Only public benchmark data (MIT and Apache-2.0) and synthetic tasks are used. Nothing comes from any employer system. | `NOTICE`, `AUDIT.md` |

## What is out of scope

- Running untrusted agent code. Agents here are model providers behind a fixed tool
  interface; the harness never runs code that a model writes.
- Denial of service against a live provider. Live runs are bounded by `max_steps`,
  `deadline_s`, `max_tokens` and the budget, but rate limiting is the provider's job.
