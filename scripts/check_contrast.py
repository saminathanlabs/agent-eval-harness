"""Check WCAG 2.x contrast of the dashboard colour tokens on its two surfaces.

Usage: python scripts/check_contrast.py [STYLE_CSS]

Reads the custom properties in src/agent_eval_harness/web/style.css and checks
the design spec's bars (docs/02-design.md section 8): text at least 4.5:1, chart
marks and control borders at least 3:1, on both the page ground and the card
panel. Grid lines and axes are recessive on purpose and are not checked.
Exit 0 when every pair meets its bar, 1 otherwise.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

DEFAULT_CSS = Path(__file__).resolve().parents[1] / "src/agent_eval_harness/web/style.css"

# (token, role, minimum ratio)
PAIRS = [
    ("ink", "body text", 4.5),
    ("muted", "secondary text", 4.5),
    ("accent", "italic headline text", 4.5),
    ("s1", "chart series 1", 3.0),
    ("s2", "chart series 2", 3.0),
    ("good", "pass status mark", 3.0),
    ("critical", "block status mark", 3.0),
    ("muted", "button border", 3.0),
]
SURFACES = ("ground", "panel")


def luminance(hex_colour: str) -> float:
    """Relative luminance as defined in WCAG 2.x."""
    channels = [int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast(a: str, b: str) -> float:
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def main() -> int:
    css_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_CSS
    tokens = dict(re.findall(r"--([a-z0-9]+):\s*(#[0-9a-fA-F]{6})", css_path.read_text("utf-8")))
    failures = 0
    for name, role, minimum in PAIRS:
        for surface in SURFACES:
            ratio = contrast(tokens[name], tokens[surface])
            ok = ratio >= minimum
            failures += not ok
            print(
                f"{'PASS' if ok else 'FAIL'}  {role:22} --{name:8} {tokens[name]} on "
                f"--{surface:6} {tokens[surface]}  {ratio:5.2f}:1 (needs {minimum}:1)"
            )
    print(f"{len(PAIRS) * len(SURFACES) - failures} of {len(PAIRS) * len(SURFACES)} pairs pass")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
