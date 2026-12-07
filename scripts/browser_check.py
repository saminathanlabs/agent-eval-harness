"""Hands-on browser test of the dashboard, run the way a human tester would.

    python scripts/browser_check.py DASHBOARD.html REPORT.json GATE_DIR OUT_DIR [--chrome PATH]

It opens the dashboard in headless Chromium with Playwright. At 1440, 768, 390
and 360 px wide it takes a screenshot of the first screen and of the whole page
and checks for horizontal overflow, console errors, page errors and network
requests. At 1440 and 390 px it also:

* walks the page with the Tab key and checks every stop shows a focus ring,
* opens and closes the table views, one by one and with "Show all tables",
* shows a chart tooltip by pointer and by keyboard focus and checks its value,
* focuses every chart mark and checks its tooltip matches its accessible name,
* checks every button is at least 44 px tall.

It also checks reduced motion (the hero animation stops), compares numbers on the
page with report.json, checks the missing-section, unreadable-data and
JavaScript-off states, and builds a second dashboard from a copy of the report
whose strings are hostile markup, to show none of it runs.

Results go to OUT_DIR/browser-check.json and the screenshots to OUT_DIR. Exit 0
when every check passes. Playwright is not a project dependency; install it in
a separate environment (pip install playwright) and point --chrome at a Chromium
or Chrome binary if Playwright's own browser is not installed.
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import hashlib
import json
import sys
from datetime import UTC, datetime
from importlib.metadata import version
from pathlib import Path
from typing import Any

from playwright.async_api import Page, async_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from agent_eval_harness.dashboard import build_dashboard  # noqa: E402

WIDTHS = (1440, 768, 390, 360)
HOSTILE = [
    "</script><script>window.__pwned = 1</script>",
    '<img src=x onerror="window.__pwned = 2">',
    '<svg onload="window.__pwned = 3"></svg>',
    '"><iframe src="javascript:window.__pwned = 4"></iframe>',
    "<!-- --> \u2028\u2029 ${window.__pwned = 5}",
]


class Log:
    def __init__(self) -> None:
        self.checks: list[dict[str, Any]] = []

    def check(self, name: str, ok: bool, detail: Any = "") -> None:
        self.checks.append({"check": name, "result": "pass" if ok else "fail", "detail": detail})
        print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")

    @property
    def failed(self) -> int:
        return sum(1 for c in self.checks if c["result"] == "fail")


async def open_page(browser: Any, url: str, width: int, reduced: bool = False) -> tuple:
    context = await browser.new_context(
        viewport={"width": width, "height": 900},
        device_scale_factor=1,
        reduced_motion="reduce" if reduced else "no-preference",
    )
    page = await context.new_page()
    console: list[str] = []
    errors: list[str] = []
    requests: list[str] = []
    dialogs: list[str] = []
    page.on("console", lambda m: console.append(f"{m.type}: {m.text}"))
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("request", lambda r: requests.append(r.url))

    async def on_dialog(d: Any) -> None:
        dialogs.append(d.message)
        await d.dismiss()

    page.on("dialog", on_dialog)
    # Count animation frames so reduced motion can be checked.
    await page.add_init_script(
        "window.__frames = 0; const raf = window.requestAnimationFrame.bind(window);"
        "window.requestAnimationFrame = (f) => { window.__frames++; return raf(f); };"
    )
    await page.goto(url)
    await page.wait_for_timeout(1500)
    return context, page, console, errors, requests, dialogs


async def tab_walk(page: Page, limit: int = 400) -> list[dict[str, Any]]:
    stops: list[dict[str, Any]] = []
    for _ in range(limit):
        await page.keyboard.press("Tab")
        info = await page.evaluate(
            """() => {
                const a = document.activeElement;
                if (!a || a === document.body) return null;
                const s = getComputedStyle(a);
                const r = a.getBoundingClientRect();
                // Chart marks show focus by thickening their hit outline, not by outline.
                const hit = a.classList.contains('mark') ? a.querySelector('.hit') : null;
                const hs = hit ? getComputedStyle(hit) : null;
                const ring = hs
                    ? hs.stroke !== 'none' && parseFloat(hs.strokeWidth) >= 2
                    : s.outlineStyle !== 'none' && parseFloat(s.outlineWidth) > 0;
                const name = a.getAttribute('aria-label') || a.textContent || '';
                return {tag: a.tagName.toLowerCase(), label: name.trim().slice(0, 60),
                        kind: hit ? 'chart mark' : 'control', outline: ring,
                        visible: r.width > 0 && r.height > 0};
            }"""
        )
        if info is None or (stops and info == stops[0]):
            break
        stops.append(info)
    return stops


async def run(args: argparse.Namespace) -> int:
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    log = Log()
    report = json.loads(Path(args.report).read_text("utf-8"))
    dashboard = Path(args.dashboard).resolve()
    url = dashboard.as_uri()

    async with async_playwright() as p:
        launch: dict[str, Any] = {"args": ["--use-gl=swiftshader", "--enable-unsafe-swiftshader"]}
        if args.chrome:
            launch["executable_path"] = args.chrome
        browser = await p.chromium.launch(**launch)
        environment = {
            "date": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "browser": f"{browser.browser_type.name} {browser.version}",
            "playwright": version("playwright"),
            "dashboard": Path(args.dashboard).name,
            "dashboard_sha256": hashlib.sha256(Path(args.dashboard).read_bytes()).hexdigest(),
            "report_git_commit": report.get("run", {}).get("git_commit"),
        }

        for width in WIDTHS:
            ctx, page, console, errors, requests, _ = await open_page(browser, url, width)
            await page.screenshot(path=str(out / f"dashboard-{width}-first-screen.png"))
            await page.screenshot(
                path=str(out / f"dashboard-{width}-full.jpg"), full_page=True, quality=70
            )
            overflow = await page.evaluate(
                "document.documentElement.scrollWidth - document.documentElement.clientWidth"
            )
            log.check(f"{width}px: no horizontal overflow", overflow <= 0, f"{overflow}px")
            bad = [c for c in console if c.startswith(("error", "warning"))]
            log.check(f"{width}px: no console errors or warnings", not bad, bad[:3])
            log.check(f"{width}px: no page errors", not errors, errors[:3])
            outside = [r for r in requests if not r.startswith("file:")]
            log.check(
                f"{width}px: no network requests", not outside and len(requests) == 1, outside[:3]
            )
            await ctx.close()

        # Keyboard, table views, tooltips: desktop and phone width.
        for width in (1440, 390):
            ctx, page, *_ = await open_page(browser, url, width)
            stops = await tab_walk(page)
            no_ring = [s for s in stops if not s["outline"]]
            marks = sum(1 for s in stops if s["kind"] == "chart mark")
            log.check(
                f"{width}px: every Tab stop shows a focus ring",
                bool(stops) and not no_ring,
                f"{len(stops)} stops ({marks} chart marks, {len(stops) - marks} controls), "
                f"{len(no_ring)} without a ring {[s['label'] for s in no_ring[:3]]}",
            )
            buttons = page.locator("button[aria-expanded]")
            count = await buttons.count()
            first = buttons.first
            await first.click()
            opened = await first.get_attribute("aria-expanded") == "true"
            table_visible = await page.locator("table:visible").count() >= 1
            await first.click()
            closed = await first.get_attribute("aria-expanded") == "false"
            log.check(
                f"{width}px: a table view opens and closes",
                opened and table_visible and closed,
                f"{count} table buttons",
            )
            await page.click("#all-tables")
            expanded = await page.locator('button[aria-expanded="true"]').count()
            pressed = await page.get_attribute("#all-tables", "aria-pressed")
            if width == 1440:
                await page.screenshot(
                    path=str(out / "dashboard-1440-all-tables.jpg"), full_page=True, quality=70
                )
            await page.click("#all-tables")
            collapsed = await page.locator('button[aria-expanded="true"]').count()
            log.check(
                f"{width}px: Show all tables opens every table and Hide closes them",
                expanded == count and pressed == "true" and collapsed == 0,
                f"opened {expanded} of {count}, then {collapsed} left open",
            )
            mark = page.locator('svg [role="img"][tabindex="0"], [role="img"][tabindex="0"]')
            target = mark.first
            await target.scroll_into_view_if_needed()
            await target.hover()
            await page.wait_for_timeout(200)
            hover_tip = await page.evaluate(
                "(() => { const t = document.querySelector('.tip'); "
                "return t && !t.hidden ? t.textContent : null; })()"
            )
            if width == 1440:
                await page.screenshot(path=str(out / "dashboard-1440-tooltip.png"))
            await page.mouse.move(0, 0)
            await target.focus()
            await page.wait_for_timeout(100)
            focus_tip = await page.evaluate(
                "(() => { const t = document.querySelector('.tip'); "
                "return t && !t.hidden ? t.textContent : null; })()"
            )
            await page.evaluate("document.activeElement.blur()")
            hidden = await page.evaluate("document.querySelector('.tip').hidden")
            log.check(
                f"{width}px: tooltip shows on hover and on keyboard focus, hides on blur",
                bool(hover_tip) and bool(focus_tip) and hidden,
                (hover_tip or "")[:80],
            )
            rate = report["taubench"]["runs"]["gpt-4o/retail"]["estimate"]["rate"]
            # The table view in the same card: the row for this mark.
            row = await target.evaluate(
                """(m) => {
                  const card = m.closest('.card');
                  const rows = card ? [...card.querySelectorAll('.tablewrap tr')] : [];
                  const hit = rows.find((r) => r.textContent.includes('gpt-4o')
                    && r.textContent.toLowerCase().includes('retail'));
                  return hit ? hit.textContent : '';
                }"""
            )
            want = f"{100 * rate:.1f}%"
            log.check(
                f"{width}px: tooltip value matches report.json and the table view",
                want in (hover_tip or "") and want in row,
                f"report.json {want}; table row {row.strip()[:60]!r}",
            )
            # Every chart mark: keyboard focus shows a tooltip with the same
            # lines as the mark's accessible name.
            per_mark = await page.evaluate(
                """(() => {
                  const marks = [...document.querySelectorAll('[role="img"][tabindex="0"]')];
                  const tip = document.querySelector('.tip');
                  const flat = (s) => (s || '').split(', ').join('');
                  const bad = [];
                  for (const m of marks) {
                    m.focus();
                    const label = m.getAttribute('aria-label');
                    if (tip.hidden || !label || flat(tip.textContent) !== flat(label)) {
                      bad.push(label);
                    }
                  }
                  document.activeElement.blur();
                  return { marks: marks.length, bad: bad.slice(0, 3), nbad: bad.length };
                })()"""
            )
            log.check(
                f"{width}px: every chart mark shows its tooltip on focus, matching its label",
                per_mark["marks"] > 0 and per_mark["nbad"] == 0,
                f"{per_mark['marks']} marks, {per_mark['nbad']} mismatched {per_mark['bad']}",
            )
            small = await page.evaluate(
                "[...document.querySelectorAll('button')]"
                ".map((b) => b.getBoundingClientRect())"
                ".filter((r) => r.width > 0 && r.height < 44).length"
            )
            log.check(f"{width}px: every button is at least 44 px tall", small == 0, f"{small}")
            await ctx.close()

        # Reduced motion: the hero loop must stop after its first frame.
        ctx, page, *_ = await open_page(browser, url, 1440)
        moving = await page.evaluate("window.__frames")
        await ctx.close()
        ctx, page, *_ = await open_page(browser, url, 1440, reduced=True)
        still = await page.evaluate("window.__frames")
        await page.screenshot(path=str(out / "dashboard-1440-reduced-motion.png"))
        await ctx.close()
        log.check(
            "reduced motion stops the hero animation",
            still <= 3 < moving,
            f"{moving} frames in 1.5 s normally, {still} with reduced motion",
        )

        # Numbers on the page against report.json.
        ctx, page, *_ = await open_page(browser, url, 1440)
        text = await page.inner_text("body")
        tb = report["taubench"]
        gpt = tb["runs"]["gpt-4o/retail"]["estimate"]["rate"]
        sonnet_cmp = tb["comparisons"]["retail"]["difference"]["mean"]
        judges = report["agreement"]["judges"]
        best = max(judges.values(), key=lambda j: j["kappa"] or -1)
        wanted = {
            "gpt-4o retail pass rate": f"{100 * gpt:.1f}%",
            "retail paired difference": f"+{100 * sonnet_cmp:.1f} points",
            f"{best['name']} kappa": f"{best['kappa']:.2f}",
        }
        for label, value in wanted.items():
            log.check(f"page shows report.json {label}", value in text, value)
        await ctx.close()

        # Empty, broken and script-less states.
        partial = copy.deepcopy(report)
        partial.pop("taubench", None)
        state = out / "state-dashboard.html"
        state.write_text(build_dashboard(partial), encoding="utf-8")
        ctx, page, _, errors, *_ = await open_page(browser, state.resolve().as_uri(), 1440)
        text = await page.inner_text("body")
        log.check(
            "a missing section shows a one-line note instead of an empty chart",
            "No τ-bench data in this report" in text and not errors,
            "τ-bench removed from the report",
        )
        await ctx.close()
        html = build_dashboard(report)
        start = html.index('id="report-data">') + len('id="report-data">')
        state.write_text(html[:start] + "{not json" + html[html.index("</script>", start) :])
        ctx, page, *_ = await open_page(browser, state.resolve().as_uri(), 1440)
        text = await page.inner_text("body")
        charts = await page.locator(".chart").count()
        meta = await page.inner_text("#meta")
        button_shown = await page.locator("#all-tables").is_visible()
        log.check(
            "unreadable report data shows a banner and no charts",
            "could not be read" in text and charts == 0,
            f"{charts} charts drawn",
        )
        log.check(
            "unreadable report data says so in the header and hides the table button",
            meta == "Report data unreadable" and not button_shown,
            f"header {meta!r}, table button shown {button_shown}",
        )
        await page.screenshot(path=str(out / "state-unreadable-data.png"))
        await ctx.close()
        context = await browser.new_context(
            viewport={"width": 1440, "height": 900}, java_script_enabled=False
        )
        page = await context.new_page()
        await page.goto(dashboard.as_uri())
        text = await page.inner_text("body")
        log.check(
            "with JavaScript off the page points to report.md",
            "needs JavaScript" in text and "report.md" in text,
            "noscript note",
        )
        await context.close()
        state.unlink()

        # Hostile strings: build a second dashboard and make sure nothing runs.
        evil = copy.deepcopy(report)
        evil["run"]["run_name"] = HOSTILE[0]
        first_cfg = next(iter(evil["configs"]))
        evil["configs"][first_cfg]["profile"] = HOSTILE[1]
        evil_judge = next(iter(evil["agreement"]["judges"]))
        evil["agreement"]["judges"][evil_judge]["name"] = HOSTILE[2]
        evil["taubench"]["runs"]["gpt-4o/retail"]["failure_types"][HOSTILE[3]] = 1
        evil["tau_failure_type_definitions"][HOSTILE[3]] = HOSTILE[4]
        gates = {
            HOSTILE[4]: json.loads(
                (Path(args.gates) / "gate-regressed.decision.json").read_text("utf-8")
            )
        }
        evil_path = out / "hostile-dashboard.html"
        evil_path.write_text(build_dashboard(evil, gates), encoding="utf-8")
        ctx, page, console, errors, requests, dialogs = await open_page(
            browser, evil_path.resolve().as_uri(), 1440
        )
        pwned = await page.evaluate("window.__pwned === undefined ? null : window.__pwned")
        injected = await page.evaluate(
            "document.querySelectorAll('img, iframe, [onerror], [onload]').length"
            " + document.scripts.length - 2"
        )
        await page.click("#all-tables")
        shown = await page.evaluate(
            "(() => { const b = document.body.cloneNode(true);"
            " b.querySelectorAll('script').forEach((s) => s.remove());"
            " return b.textContent; })()"
        )
        # Failure-type labels show underscores as spaces, so accept either form.
        missing = [s for s in HOSTILE[:4] if s not in shown and s.replace("_", " ") not in shown]
        literal = not missing
        log.check(
            "hostile strings render as text and never run",
            pwned is None and injected == 0 and not dialogs and not errors and literal,
            f"pwned={pwned} injected={injected} dialogs={dialogs} not shown as text={missing}",
        )
        await page.screenshot(path=str(out / "hostile-dashboard-1440.png"))
        await ctx.close()
        evil_path.unlink()
        await browser.close()

    (out / "browser-check.json").write_text(
        json.dumps(
            {"environment": environment, "checks": log.checks, "failed": log.failed}, indent=2
        )
        + "\n",
        "utf-8",
    )
    print(f"{len(log.checks) - log.failed} of {len(log.checks)} checks passed")
    return 0 if log.failed == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dashboard")
    parser.add_argument("report")
    parser.add_argument("gates", help="folder with gate-regressed.decision.json")
    parser.add_argument("out")
    parser.add_argument("--chrome", help="path to a Chromium or Chrome binary")
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
