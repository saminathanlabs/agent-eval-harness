"""Fail the build if a key-shaped string or a committed .env file is in the repository.

Standard library only, so it runs before any dependency is installed.

Which files are scanned:
    * Inside a git work tree: every file git would commit, that is
      ``git ls-files --cached --others --exclude-standard`` (tracked files plus new,
      not-ignored files). In CI the checkout holds only tracked files, so this is
      exactly ``git ls-files``; locally it also catches a secret in a file that has
      not been added yet.
    * Otherwise: every file under the repository root.
    * Always skipped: anything under .git, .venv, venv, runs, __pycache__, tool
      caches and node_modules, symlinks, binary files (a NUL byte in the first
      8 KiB) and files over 2 MB.

What is flagged:
    Anthropic, OpenAI, GitHub, AWS access key, Google API key and Slack token
    shapes, PEM private key headers, and committed .env files (``.env.example``,
    ``.env.sample`` and ``.env.template`` are allowed).

A line that intentionally holds a fake key (a test fixture for the redactor, say)
can be exempted with the marker ``pragma: allowlist secret`` on the same line,
the convention detect-secrets uses.

Output is ``path:line: kind: masked preview``; the secret itself is never printed.
Exit status is 1 if anything is found, 0 otherwise.

Usage:
    python scripts/scan_secrets.py [--root DIR]
"""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path

MAX_BYTES = 2 * 1024 * 1024
SNIFF_BYTES = 8192
SKIP_DIRS = frozenset(
    {
        ".git",
        ".venv",
        "venv",
        "runs",
        "__pycache__",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
        ".hypothesis",
        "node_modules",
        "htmlcov",
    }
)
ALLOWED_ENV_FILES = frozenset({".env.example", ".env.sample", ".env.template"})
ALLOW_MARKER = "pragma: allowlist secret"

# Why the prefixes are built from pieces: no complete key prefix appears literally
# in this file, so the scanner can scan itself like any other file and cannot trip
# on its own pattern source, now or after an edit. The alternative, excluding this
# path from the scan, would leave a file where a real key could hide unnoticed.
_DASH = "-"
_ANTHROPIC = "sk" + _DASH + "ant" + _DASH
_OPENAI = "sk" + _DASH
_GITHUB_PAT = "github" + "_pat_"
_PEM = _DASH * 5 + "BEGIN "
_BOUNDARY = r"(?<![A-Za-z0-9_\-])"

PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("anthropic-api-key", re.compile(_BOUNDARY + re.escape(_ANTHROPIC) + r"[A-Za-z0-9_\-]{20,}")),
    (
        "openai-api-key",
        re.compile(_BOUNDARY + re.escape(_OPENAI) + r"(?:proj|svcacct|admin)-[A-Za-z0-9_\-]{20,}"),
    ),
    ("openai-api-key", re.compile(_BOUNDARY + re.escape(_OPENAI) + r"[A-Za-z0-9]{32,}")),
    ("github-token", re.compile(r"\bgh" + r"[pousr]_[A-Za-z0-9]{36,}")),
    ("github-token", re.compile(r"\b" + _GITHUB_PAT + r"[A-Za-z0-9_]{22,}")),
    ("aws-access-key-id", re.compile(r"\bAK" + r"IA[0-9A-Z]{16}\b")),
    ("google-api-key", re.compile(r"\bAI" + r"za[0-9A-Za-z_\-]{30,}")),
    ("slack-token", re.compile(r"\bxo" + r"x[abprs]-[A-Za-z0-9\-]{10,}")),
    (
        "private-key",
        re.compile(
            re.escape(_PEM) + r"(?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?" + re.escape(_DASH * 5)
        ),
    ),
)


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    kind: str
    preview: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.kind}: {self.preview}"


def mask(token: str, kind: str) -> str:
    """Keep only a short, non-secret prefix and the length."""
    if kind == "private-key":
        return token  # the PEM header line is not itself secret
    keep = min(8, len(token) // 4)
    return f"{token[:keep]}{'*' * 8} ({len(token)} chars)"


def _git_files(root: Path) -> list[Path] | None:
    git = shutil.which("git")
    if git is None:
        return None
    try:
        # Fixed argv, no shell, and git is resolved to an absolute path above.
        inside = subprocess.run(  # noqa: S603
            [git, "-C", str(root), "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            text=True,
            check=False,
        )
        if inside.returncode != 0 or inside.stdout.strip() != "true":
            return None
        listed = subprocess.run(  # noqa: S603
            [git, "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
            capture_output=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    names = [n for n in listed.stdout.decode("utf-8", "surrogateescape").split("\0") if n]
    return [root / n for n in names]


def _walk_files(root: Path) -> Iterator[Path]:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS)
        for name in sorted(filenames):
            yield Path(dirpath) / name


def candidate_files(root: Path) -> list[Path]:
    files = _git_files(root)
    if files is None:
        files = list(_walk_files(root))
    keep = []
    for path in files:
        rel = path.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts[:-1]):
            continue
        if path.is_symlink() or not path.is_file():
            continue  # deleted-but-tracked files, symlinks, sockets
        keep.append(path)
    return sorted(set(keep))


def is_env_file(name: str) -> bool:
    if name in ALLOWED_ENV_FILES:
        return False
    return name == ".env" or name.startswith(".env.") or name.endswith(".env")


def scan_text(rel: str, text: str) -> Iterator[Finding]:
    for number, line in enumerate(text.splitlines(), start=1):
        if ALLOW_MARKER in line:
            continue
        seen: set[tuple[int, int]] = set()
        for kind, pattern in PATTERNS:
            for match in pattern.finditer(line):
                if match.span() in seen:
                    continue
                seen.add(match.span())
                yield Finding(rel, number, kind, mask(match.group(0), kind))


def scan_file(root: Path, path: Path) -> Iterator[Finding]:
    rel = path.relative_to(root).as_posix()
    if is_env_file(path.name):
        yield Finding(rel, 0, "env-file", ".env files must not be committed")
    try:
        if path.stat().st_size > MAX_BYTES:
            return
        data = path.read_bytes()
    except OSError as exc:
        print(f"warning: cannot read {rel}: {exc}", file=sys.stderr)
        return
    if b"\0" in data[:SNIFF_BYTES]:
        return
    yield from scan_text(rel, data.decode("utf-8", errors="replace"))


def scan(root: Path, files: Iterable[Path]) -> list[Finding]:
    findings: list[Finding] = []
    for path in files:
        findings.extend(scan_file(root, path))
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument(
        "--root",
        type=Path,
        default=Path(__file__).resolve().parents[1],
        help="repository root (default: the parent of scripts/)",
    )
    args = parser.parse_args(argv)
    root = args.root.resolve()
    files = candidate_files(root)
    findings = scan(root, files)
    for finding in findings:
        print(finding)
    if findings:
        print(f"secret scan: {len(findings)} finding(s) in {len(files)} files", file=sys.stderr)
        return 1
    print(f"secret scan: no findings in {len(files)} files", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
