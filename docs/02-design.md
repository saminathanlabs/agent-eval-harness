# 02. Design: Evaluation Dashboard

| Field | Value |
|---|---|
| Status | v1, approved for build |
| Date | 2026-12-07 |
| Inputs | [PRD](01-prd.md) (FR-15, NFR-08, AC-09), [Epics](epics-and-stories.md) (E9-S2), [Architecture](03-architecture.md) (ADR-006, §6) |
| Style reference | Motion Lab, style 30 "Race Telemetry" (ground `#0b0f0d`, ink `#e9efe9`, accent `#e24b4a`, second `#5dcaa5`, muted `#7f948a`) |
| Chart method | The dataviz method: form first, color by job, palette validated by script, thin marks, legend for ≥ 2 series, table view for every chart |

## 1. Purpose

One offline HTML file that lets a reviewer answer five questions in under a minute:

1. What do real agents' pass rates look like with honest error bars? (τ-bench trajectories)
2. Do the harness's intervals contain the truth? (fixtures with planted rates)
3. Does the gate catch a regression and leave a no-op alone, and how small a drop can it see?
4. Is the grading method trustworthy? (PandaLM human labels)
5. What does each configuration cost and how slow is it?

## 2. Framing rules (from the advisor review)

1. It is calibration telemetry, not a race or leaderboard. No podium, no "winner", no ranking language. Fixtures appear in a fixed order, never sorted by score.
2. Every number carries a basis badge: `REAL` (recorded model trajectories or human labels), `SIMULATED` (fixtures, simulated latency), `PROJECTED` (cost from a price table, not billed).
3. A "What is real, what is simulated" strip appears above the first number.
4. Fixtures are named by what they are (`fixture-reliable`, `fixture-brittle`, `fixture-gullible`), each shown with its planted true rate.

## 3. Visual language

| Token | Value | Use |
|---|---|---|
| `--ground` | `#0b0f0d` | Page |
| `--panel` | `#121815` | Cards and chart surfaces |
| `--ink` | `#e9efe9` | Primary text (15.4:1 on panel) |
| `--muted` | `#7f948a` | Secondary text, axis ticks (5.6:1 on panel) |
| `--hair` | `#24302a` | Gridlines and hairline borders |
| `--axis` | `#3a4a42` | Baselines |
| `--accent` | `#e24b4a` | Brand accent: italic second headline line, focus ring, hero scan line. Never a data series |
| `--series-1` | `#3fae8c` | Single-series marks; first real model (a darker step of the Race Telemetry teal, which failed the lightness band) |
| `--series-2` | `#e76624` | Second real model |
| `--good` | `#0aac23` | Gate PASS, with check icon and the word PASS |
| `--critical` | `#dc3c3d` | Gate BLOCK and missed intervals, with cross icon and the word BLOCK or MISS |

Palette check (run with the dataviz validator against `--panel`): series-1 and series-2 pass the lightness band, chroma floor, CVD separation (worst ΔE 11.9 deutan) and normal-vision floor (ΔE 26.0), and both clear 3:1 contrast. The command and output are recorded in docs/05-test-report.md.

**Type.** Headlines use a serif stack (`"Instrument Serif", "Iowan Old Style", Georgia, serif`), large, with the second line italic in the accent. No web font is fetched, so the system serif renders. Numbers, the hero figure, labels and body text use the system sans (`system-ui, -apple-system, "Segoe UI", sans-serif`). Small uppercase labels use the system monospace stack. Table columns and axis ticks use tabular figures; standalone figures use proportional figures.

**Marks.** 2 px lines with round caps; markers at least 8 px with a 2 px panel-colored ring; bars at most 24 px thick with 4 px rounded data ends; hairline solid gridlines; area washes at 10% opacity.

## 4. Layout

Desktop (≥ 1100 px): a 12-column grid with a 1180 px max width. Tablet (720 to 1099 px): two columns. Phone (< 720 px): one column, 16 px side padding, charts full width.

| Order | Section | Content |
|---|---|---|
| 0 | Top bar | Product name, run date, schema version, "Show all tables" toggle |
| 1 | Hero | Headline "Measure the agent. / Then measure the measurement." Hero canvas (section 6). One hero figure: observed coverage of the 95% intervals across simulated runs. The real/simulated strip |
| 2 | Real trajectories (τ-bench) | Interval plot of pass rate with 95% CI for 2 models × 2 domains; pass^k line chart per domain (2 series each, small multiples); paired difference stat tile per domain; failure types as horizontal bars, small multiples per model |
| 3 | Calibration | Interval plot: each fixture's estimated rate and CI with its planted rate as a tick; coverage table from the simulation grid |
| 4 | Regression gate | Two verdict cards (no-op and planted regression): paired difference with CI against the −τ line, verdict, MDE; power curve (power vs planted drop) with the MDE marked |
| 5 | Judge agreement | Interval plot of Cohen's kappa with CI for the three annotator pairs and two recorded judges against the 0.6 bar; raw agreement in the table view |
| 6 | Cost and latency | Table per fixture: projected cost per task, projected cost per success, p50 and p95 simulated latency, steps per attempt; one bar chart of cost per success |
| 7 | Provenance | Package version, git commit, suite hashes, data sources with licenses and pinned commits, links to report.md |

## 5. Components

| Component | Spec |
|---|---|
| Basis badge | Monospace caps in a 1 px hairline pill: `REAL`, `SIMULATED`, `PROJECTED`. Text in ink; never color alone |
| Interval plot | One row per item; label left (sans, ink); horizontal CI line 2 px in series color; point marker 10 px; optional reference tick (planted truth, 2 px ink, 14 px tall) and optional vertical reference line (−τ or 0.6) in muted with a direct label. Value at the row end in text ink |
| Line chart | 2 px lines; end-dot markers; direct labels at line ends when ≤ 4 series and they do not collide, legend always present for ≥ 2 series; crosshair and tooltip on hover and focus |
| Horizontal bars | ≤ 24 px, rounded data end, value at the tip; one color per chart (series color of the model in that facet) |
| Stat tile | Label (sentence case), value (sans semibold), optional signed delta with its CI in muted text |
| Verdict card | Status icon plus the word PASS or BLOCK, the rule in plain words, the numbers (mean difference, CI, τ, MDE), basis badge |
| Table view | Every chart has a "Table" toggle button below it (`aria-expanded`); the table has a caption, `scope` headers and tabular numbers |
| Tooltip | Follows pointer or focused mark; shows item, value and CI; never the only way to read a value |

## 6. Hero scene (Race Telemetry signature)

A canvas that reads like a telemetry timing screen. Each horizontal trace is one simulated evaluation run's 95% interval for the same fixture, drawn from the coverage simulation stored in the report (100 runs). A vertical line marks the planted true rate. Traces that contain the truth are drawn in muted teal; traces that miss it flash briefly in `--critical` and stay marked. A scan line (accent) sweeps down the stack like a sector timer; the cursor moves the scan line and highlights the nearest run, showing its interval in a small caption. With the cursor idle, the scan line follows its own path. The caption under the canvas states plainly: "Each line is one simulated run of the harness on a fixture with a planted 0.70 pass rate. Red lines missed the truth."

Rules: the scene uses only data embedded in the report; it pauses when off screen (IntersectionObserver); device pixel ratio is capped at 2; size follows its container (ResizeObserver); with `prefers-reduced-motion: reduce` it renders one static frame with all traces and no scan line.

## 7. States

| State | Behavior |
|---|---|
| Section data missing | The section shows a one-line note ("No τ-bench data in this report. Run `agent-eval taubench import`.") instead of an empty chart |
| Invalid or unparseable data | A banner at the top states that the report data could not be read; no charts render |
| No JavaScript | A `<noscript>` note points to `report.md` next to the file |
| Hover and focus | Same tooltip for both; visible 2 px accent focus ring on every interactive element |
| Reduced motion | No animation anywhere; hero static |

## 8. Responsive and accessibility

1. Tested at 360, 390, 768 and 1440 px wide: no horizontal page scroll, no overlap, no clipped labels.
2. Every control is a native `<button>`; all reachable by Tab with a visible focus ring; touch targets at least 44 px.
3. Charts are SVG with `role="img"` and an `aria-label` that states the main finding; the table view is the full equivalent.
4. Text contrast at least 4.5:1; marks at least 3:1 against the panel.
5. Identity never relies on color alone: legends, direct labels, icons and words.

## 9. Security

1. Report data sits in `<script type="application/json">` with `<`, `>`, `&`, U+2028 and U+2029 escaped as `\u` sequences.
2. All text enters the DOM through `textContent` or `createTextNode`; SVG is built with `createElementNS`. No `innerHTML` with data.
3. Content Security Policy in a meta tag: `default-src 'none'; script-src 'sha256-…'; style-src 'sha256-…'; img-src data:; connect-src 'none'; base-uri 'none'; form-action 'none'`. No external requests of any kind.
4. A hostile-strings test report (script tags, quotes, U+2028) is rendered in Playwright; the test passes when no script runs and the text shows literally.

## 10. Copy

Plain, short, specific. Headings say what the chart shows ("Intervals vs planted truth"), subtitles say what to notice in one sentence. No em dashes. Numbers to one decimal place for percentages, two for kappa.

## 11. Manual test plan (recorded in docs/05-test-report.md)

1. Open the file from disk in headless Chrome at 1440, 768, 390 and 360 px; screenshot each.
2. Check the console has no errors and no network requests are made.
3. Tab through every control; confirm focus is visible and tables toggle.
4. Hover a mark in each chart; confirm the tooltip matches the table view.
5. Emulate `prefers-reduced-motion: reduce`; confirm the hero is static.
6. Load the hostile-strings report; confirm no script executes.
7. Compare three numbers on the page with `report.json` by hand.
