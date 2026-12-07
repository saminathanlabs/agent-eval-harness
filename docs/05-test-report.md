# Test report: Agent Eval Harness v0.1.0

| Field | Value |
|---|---|
| Status | Final for v0.1.0 |
| Date | 2026-12-07 |
| Role | Tester (fifth phase, after product, design, architecture and build) |
| Scope | The package, its CLI, the regression gate, the evidence run and the HTML dashboard |
| Code under test | Commit `6aed9f1` for `src/`, `tests/` and `pyproject.toml` (unchanged since; later commits do not change these paths) |
| Commit IDs | Original IDs from before the 2026-12-07 history rewrite; [BRANCHES.md](../BRANCHES.md#history-rewrite) maps them to the published commits |
| Result | **Pass.** 21 of 21 automated checks, 39 of 39 hands-on browser checks, 16 of 16 colour contrast pairs. One known accessibility limit is recorded in section 7 |

## 1. Summary

1. **Automated checks: 21 of 21 pass.** 821 tests on Python 3.12 and on Python 3.11, 99.21% line coverage, ruff lint and format, mypy strict, bandit, a secret scan, a colour contrast check, pip-audit, suite checksums, a clean install of the package, the CLI, and the regression gate on fresh runs against the committed baseline (a no-op passes with exit 0, a planted regression blocks with exit 1).
2. **Hands-on browser test: 39 of 39 pass.** The dashboard was opened from disk in headless Chrome at 1440, 768, 390 and 360 px, walked with the keyboard, hovered, toggled, run with reduced motion, compared with `report.json`, broken on purpose and attacked with hostile strings. Every step of the design's manual test plan is covered (section 4).
3. **Defects: 4 found in the browser and contrast pass, all fixed and re-tested** (section 6). Earlier defects found by the unit tests and scanners during the build are listed too.
4. **Not tested here:** the Docker image (not built during this audit; the CI `docker` job builds and runs it), the GitHub Actions run (jobs did not start while the repository was private) and any live model (no paid calls by design). Section 8 explains each. **Update:** after the repository was made public, run 47912284113 (attempt 2) passed all six CI jobs on `125929c`, including the Docker image build and run on `linux/amd64` and `linux/arm64`.

## 2. Environment

| Item | Value |
|---|---|
| OS | Linux (cloud container) |
| Python | 3.12.3 (main) and 3.11.18 (second interpreter) |
| Browser | Chrome for Testing headless shell 159.0.8154.6, flags `--use-gl=swiftshader --enable-unsafe-swiftshader` |
| Browser driver | Playwright 1.65.3 (installed outside the project; not a project dependency) |
| Palette validator | External palette validator `validate_palette.js` (Node, not part of this repository); output in [palette-check.txt](test-evidence/browser/palette-check.txt) |
| Network | Tests block sockets (`tests/conftest.py`); the dashboard is opened from a `file://` URL |
| Spend | 0 USD. No API key was present and no paid call was made |

The browser results file records the browser, the Playwright version and the sha256 of the dashboard it tested: [browser-check.json](test-evidence/browser/browser-check.json).

## 3. Test levels

| Level | What | How | Evidence |
|---|---|---|---|
| Unit and property | Statistics, gate, checkers, schema validator, calculator, redaction, agreement, taxonomy, importers, report, dashboard builder, CLI | pytest, 821 tests, on 3.12 and 3.11 | [pytest-py312](../evidence/checks/pytest-py312.txt), [pytest-py311](../evidence/checks/pytest-py311.txt), [coverage](../evidence/checks/coverage.txt) |
| Static | Lint, format, types | ruff, ruff format, mypy strict | [ruff-lint](../evidence/checks/ruff-lint.txt), [ruff-format](../evidence/checks/ruff-format.txt), [mypy-strict](../evidence/checks/mypy-strict.txt) |
| Security | Code smells, known vulnerable dependencies, committed secrets | bandit, pip-audit with hashes, secret scan | [bandit](../evidence/checks/bandit.txt), [pip-audit](../evidence/checks/pip-audit.txt), [secret-scan](../evidence/checks/secret-scan.txt) |
| Data integrity | Every bundled data file against its sha256 | `agent-eval suites verify` | [suites-verify](../evidence/checks/suites-verify.txt), [suites-list](../evidence/checks/suites-list.txt) |
| Packaging | Install into a fresh virtual environment, run the CLI | `python -m venv`, `pip install .`, `agent-eval --version`, `--help`, `gate --help` | [clean-install](../evidence/checks/clean-install.txt), [pip-install](../evidence/checks/pip-install.txt), [cli-version](../evidence/checks/cli-version.txt), [cli-help](../evidence/checks/cli-help.txt), [cli-gate-help](../evidence/checks/cli-gate-help.txt) |
| End to end | Fresh runs gated against the committed baseline | `agent-eval run` then `agent-eval gate` | [gate-run-noop](../evidence/checks/gate-run-noop.txt), [gate-noop-committed](../evidence/checks/gate-noop-committed.txt) (exit 0), [gate-run-regressed](../evidence/checks/gate-run-regressed.txt), [gate-regressed-committed](../evidence/checks/gate-regressed-committed.txt) (exit 1, as expected) |
| Accessibility | Colour contrast of text, marks and button borders | `scripts/check_contrast.py` | [colour-contrast](../evidence/checks/colour-contrast.txt) |
| Browser (manual plan) | The dashboard as a person uses it | `scripts/browser_check.py` with Playwright | Section 5 |

Every file under `evidence/checks/` starts with the exact command, the commit, a count of uncommitted source changes (0 in every file) and the UTC time, and ends with the exit code and the expected exit code. `scripts/collect_evidence.sh` regenerates all of them.

## 4. Design test plan coverage

The design spec ([02-design.md](02-design.md), section 11) set seven manual steps. Each maps to checks in the log in section 5.

| Step | Plan | Checks | Result |
|---|---|---|---|
| 1 | Open from disk at 1440, 768, 390 and 360 px; screenshot each | 1, 5, 9, 13 and the screenshots below | Pass |
| 2 | No console errors and no network requests | 2 to 4, 6 to 8, 10 to 12, 14 to 16 | Pass |
| 3 | Tab through every control; focus visible; tables toggle | 17 to 19, 24 to 26 | Pass. 98 Tab stops at 1440 px and 100 at 390 px, every one with a visible ring; all 15 tables open and close |
| 4 | Hover a mark; the tooltip matches the table view | 20 to 22, 27 to 29 | Pass. The gpt-4o retail tooltip reads 60.4% by pointer and by keyboard, and so do `report.json` and the table row. All 82 chart marks show a tooltip on focus that matches their accessible name |
| 5 | Reduced motion keeps the hero static | 31 | Pass. 92 animation frames in 1.5 s normally, 0 with `prefers-reduced-motion: reduce` |
| 6 | A hostile-strings report runs no script | 39 | Pass. Script tags, event handlers, quotes, `</script>` and U+2028 and U+2029 in every string field render as text; no script ran, no element was injected, no dialog opened |
| 7 | Three numbers on the page match `report.json` | 32 to 34 | Pass. gpt-4o retail 60.4%, retail paired difference +8.8 points, GPT-3.5 judge kappa 0.48 |

The design's states, accessibility and security rules (sections 7 to 9) are covered as follows.

| Rule | Checks or evidence | Result |
|---|---|---|
| Missing section shows a one-line note | 35 | Pass |
| Unreadable data shows a banner and no charts | 36, 37 | Pass after a fix (defect D3) |
| No JavaScript shows a note pointing to `report.md` | 38 | Pass |
| Same tooltip for hover and focus; 2 px accent focus ring | 17, 20, 22, 24, 27, 29 | Pass |
| No horizontal scroll at 360 to 1440 px; no clipped labels | 1, 5, 9, 13; screenshots | Pass after fixes (defects D1 and D2) |
| Native buttons, all reachable by Tab, at least 44 px | 17, 23, 24, 30 | Pass |
| Text contrast at least 4.5:1; marks at least 3:1 | [colour-contrast](../evidence/checks/colour-contrast.txt) | Pass after a fix (defect D4) |
| Identity never relies on colour alone | Legends, direct labels, PASS and BLOCK words with icons; [palette-check](test-evidence/browser/palette-check.txt) | Pass with a recorded limit (section 7) |
| Escaped JSON, `textContent` only, hash-based CSP, no external requests | 4, 8, 12, 16, 39; `tests/test_dashboard.py` | Pass |

## 5. Browser pass/fail log

Run: `python scripts/browser_check.py evidence/demo/dashboard.html evidence/demo/fixtures/report.json evidence/demo docs/test-evidence/browser --chrome <path>`. Raw output: [browser-check.log](test-evidence/browser/browser-check.log) and [browser-check.json](test-evidence/browser/browser-check.json).

| # | Check | Result | Detail |
|---|---|---|---|
| 1 | 1440px: no horizontal overflow | PASS | 0px |
| 2 | 1440px: no console errors or warnings | PASS | [] |
| 3 | 1440px: no page errors | PASS | [] |
| 4 | 1440px: no network requests | PASS | [] |
| 5 | 768px: no horizontal overflow | PASS | 0px |
| 6 | 768px: no console errors or warnings | PASS | [] |
| 7 | 768px: no page errors | PASS | [] |
| 8 | 768px: no network requests | PASS | [] |
| 9 | 390px: no horizontal overflow | PASS | 0px |
| 10 | 390px: no console errors or warnings | PASS | [] |
| 11 | 390px: no page errors | PASS | [] |
| 12 | 390px: no network requests | PASS | [] |
| 13 | 360px: no horizontal overflow | PASS | 0px |
| 14 | 360px: no console errors or warnings | PASS | [] |
| 15 | 360px: no page errors | PASS | [] |
| 16 | 360px: no network requests | PASS | [] |
| 17 | 1440px: every Tab stop shows a focus ring | PASS | 98 stops (82 chart marks, 16 controls), 0 without a ring |
| 18 | 1440px: a table view opens and closes | PASS | 15 table buttons |
| 19 | 1440px: Show all tables opens every table and Hide closes them | PASS | opened 15 of 15, then 0 left open |
| 20 | 1440px: tooltip shows on hover and on keyboard focus, hides on blur | PASS | gpt-4o, retail · Pass rate 60.4% · 95% CI 53.0% to 67.4% · 115 tasks × 4 trials |
| 21 | 1440px: tooltip value matches report.json and the table view | PASS | 60.4% in report.json, the tooltip and the table row |
| 22 | 1440px: every chart mark shows its tooltip on focus, matching its label | PASS | 82 marks, 0 mismatched |
| 23 | 1440px: every button is at least 44 px tall | PASS | 0 buttons under 44 px |
| 24 | 390px: every Tab stop shows a focus ring | PASS | 100 stops (82 chart marks, 18 controls), 0 without a ring |
| 25 | 390px: a table view opens and closes | PASS | 15 table buttons |
| 26 | 390px: Show all tables opens every table and Hide closes them | PASS | opened 15 of 15, then 0 left open |
| 27 | 390px: tooltip shows on hover and on keyboard focus, hides on blur | PASS | gpt-4o, retail · Pass rate 60.4% · 95% CI 53.0% to 67.4% · 115 tasks × 4 trials |
| 28 | 390px: tooltip value matches report.json and the table view | PASS | 60.4% in report.json, the tooltip and the table row |
| 29 | 390px: every chart mark shows its tooltip on focus, matching its label | PASS | 82 marks, 0 mismatched |
| 30 | 390px: every button is at least 44 px tall | PASS | 0 buttons under 44 px |
| 31 | reduced motion stops the hero animation | PASS | 92 frames in 1.5 s normally, 0 with reduced motion |
| 32 | page shows report.json gpt-4o retail pass rate | PASS | 60.4% |
| 33 | page shows report.json retail paired difference | PASS | +8.8 points |
| 34 | page shows report.json GPT-3.5 (gpt-3.5-turbo) kappa | PASS | 0.48 |
| 35 | a missing section shows a one-line note instead of an empty chart | PASS | τ-bench removed from the report |
| 36 | unreadable report data shows a banner and no charts | PASS | 0 charts drawn |
| 37 | unreadable report data says so in the header and hides the table button | PASS | header 'Report data unreadable', table button shown False |
| 38 | with JavaScript off the page points to report.md | PASS | noscript note |
| 39 | hostile strings render as text and never run | PASS | pwned=None injected=0 dialogs=[] not shown as text=[] |

### Screenshots

| View | File |
|---|---|
| Desktop, first screen | ![1440 px first screen](test-evidence/browser/dashboard-1440-first-screen.png) |
| Tablet, first screen | ![768 px first screen](test-evidence/browser/dashboard-768-first-screen.png) |
| Phone, first screen | ![390 px first screen](test-evidence/browser/dashboard-390-first-screen.png) |
| Small phone, first screen | ![360 px first screen](test-evidence/browser/dashboard-360-first-screen.png) |
| Tooltip on a chart mark | ![Tooltip](test-evidence/browser/dashboard-1440-tooltip.png) |
| Reduced motion | ![Reduced motion](test-evidence/browser/dashboard-1440-reduced-motion.png) |
| Unreadable report data | ![Unreadable data banner](test-evidence/browser/state-unreadable-data.png) |
| Hostile strings shown as text | ![Hostile strings](test-evidence/browser/hostile-dashboard-1440.png) |

Full-page captures: [1440](test-evidence/browser/dashboard-1440-full.jpg), [1440 with all tables open](test-evidence/browser/dashboard-1440-all-tables.jpg), [768](test-evidence/browser/dashboard-768-full.jpg), [390](test-evidence/browser/dashboard-390-full.jpg), [360](test-evidence/browser/dashboard-360-full.jpg).

## 6. Defects

### Found in the browser and contrast pass (all fixed and re-tested)

| ID | Severity | Defect | Fix | Commit | Re-test |
|---|---|---|---|---|---|
| D1 | Medium | On phones (under 420 px) the horizontal bar charts squeezed long labels into a narrow column, so names were cut or overlapped the bars | Bars stack: the label sits on its own line above each bar below 420 px wide | `7fbe68b` | Checks 9 to 16; 390 and 360 px screenshots |
| D2 | Low | On phones the interval plot's value labels could sit on top of an interval line and become hard to read | Labels get a halo in the panel colour | `7fbe68b` | 390 and 360 px screenshots |
| D3 | Low | With unreadable report data, the header still said "Loading report" and the "Show all tables" button stayed visible but did nothing | The header says "Report data unreadable" and the button is hidden | `5ae800f` | Check 37 |
| D4 | Low | Button borders used the axis colour, 1.9:1 against the card (design asks 3:1 for control boundaries) | Borders use the muted text colour, 5.6:1; a contrast check now runs in CI, `make security` and the evidence script | `6aed9f1` | [colour-contrast](../evidence/checks/colour-contrast.txt) |

### Found during the build by tests, scanners and review (fixed before v0.1.0)

| Area | Defect | Fix |
|---|---|---|
| Python 3.11 | A dataclass default built from a `MappingProxyType` failed on 3.11 only | Default factory; the suite runs on 3.11 and 3.12 |
| Gate | A design check and its error path were missing for inputs that break the gate's contract | `GateInputError`, exit code 2, tests |
| Labeling | Short rows in an imported label sheet crashed the import; the sheet also lacked the agent's tool calls, so a labeler could not judge write actions | Missing cells read as empty; an `actions` column was added |
| Calculator | An expression with a leading space was refused | `safe_math` strips the input before parsing |
| Tests | Stand-ins for the Anthropic SDK did not match its interface | Stand-ins rebuilt to the SDK's shapes |
| Docs | A code comment described the simulated agents in a way that could read as model results | Rewritten; every simulated output is labeled as simulated |
| Static | Ruff and bandit findings in the first build | Fixed at the source, no blanket ignores |

## 7. Palette and colour

| Check | Result | Evidence |
|---|---|---|
| Chart series pair (green `#3fae8c`, orange `#e76624`) on the card | Pass on all five checks, including colour-vision deficiency separation (ΔE 11.9) | [palette-check](test-evidence/browser/palette-check.txt) |
| Status pair (pass `#0aac23`, block `#dc3c3d`) | **Fails colour-vision deficiency separation (ΔE 4.0 for deuteranopia)** | [palette-check](test-evidence/browser/palette-check.txt) |
| Text, marks and button borders against both surfaces | 16 of 16 pairs pass | [colour-contrast](../evidence/checks/colour-contrast.txt) |

The status pair is kept as a known limit because red and green carry the conventional meaning for a gate. The dashboard never relies on the colour: every verdict shows a check or cross icon and the word PASS or BLOCK, and each gate table has a "Blocked" column with yes or no.

## 8. Not tested here

| Item | Why | What exists instead |
|---|---|---|
| Docker image | The build environment had no Docker engine, so the image was not built during this audit | `Dockerfile` (base image pinned by digest to a multi-platform index, no secret baked in, runs as non-root uid `10001`). The CI `docker` job builds the image for `linux/amd64` and `linux/arm64` and runs `--version` and `suites verify` on each. The image is meant to run on Linux, on macOS through Docker Desktop, and on Windows through Docker Desktop with the WSL 2 backend; the first CI run on GitHub is the first build. Build locally with `docker build -t agent-eval-harness .` Update: CI run 47912284113 (attempt 2) passed this job on `125929c`. |
| GitHub Actions run | Jobs were not started while the repository was private. This is an account-level setting, not a workflow error; nothing was changed and nothing was paid | The same checks were run locally and saved in `evidence/checks/`; the workflow is in `.github/workflows/ci.yml`. Update: attempt 2 of run 47912284113, started after the repository was made public, passed all six jobs on `125929c`. |
| Live models | No paid calls, by requirement | `configs/live-anthropic.yaml`, off by default, with a spend guard covered by `tests/test_runner.py` |
| In-domain LLM judge | Needs at least 100 human labels | The blind labeling workflow and its tests; see [LABELING.md](LABELING.md) |
| Browsers other than Chromium | Not installed here | The page uses standard DOM and SVG only |

## 9. How to reproduce

```bash
scripts/collect_evidence.sh .venv/bin/python /path/to/python3.11   # all automated checks into evidence/checks/
agent-eval demo --out evidence/demo --reps 1000                     # the evidence run and dashboard
python scripts/check_contrast.py                                    # colour contrast
# browser test, from an environment with Playwright installed:
python scripts/browser_check.py evidence/demo/dashboard.html evidence/demo/fixtures/report.json \
  evidence/demo docs/test-evidence/browser --chrome /path/to/chrome
```
