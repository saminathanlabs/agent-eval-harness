#!/usr/bin/env bash
# Re-run every quality, security and packaging check and save the output under
# evidence/checks/, one file per check, each starting with the command, the commit
# and the exit code. AUDIT.md cites these files.
#
#   scripts/collect_evidence.sh [PYTHON] [PYTHON311]
#
# PYTHON is an interpreter whose environment has the hash-locked dev set installed
# (requirements/ci.txt), for example .venv/bin/python after `make install`.
# PYTHON311, if given, re-runs the tests on Python 3.11.
# Offline except pip-audit (vulnerability database) and the clean install
# (downloads PyYAML and hatchling from PyPI). Spends nothing.
set -uo pipefail

PY="${1:-.venv/bin/python}"
PY311="${2:-}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/evidence/checks"
cd "$ROOT" || exit 2
mkdir -p "$OUT"
COMMIT="$(git rev-parse HEAD 2>/dev/null || echo unknown)"
DIRTY="$(git status --porcelain --untracked-files=no -- src tests pyproject.toml 2>/dev/null | wc -l)"
failures=0

record() {  # [EXPECT=n] record NAME COMMAND...   (EXPECT is the wanted exit code, 0 by default)
  local name="$1"; shift
  local want="${EXPECT:-0}"
  local file="$OUT/$name.txt"
  {
    echo "\$ $*"
    echo "# commit $COMMIT (uncommitted changes in src, tests, pyproject: $DIRTY files)"
    echo "# date $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    echo
  } > "$file"
  "$@" >> "$file" 2>&1
  local code=$?
  echo >> "$file"
  echo "# exit $code (expected $want)" >> "$file"
  printf '%-26s exit %s (expected %s)\n' "$name" "$code" "$want"
  [ "$code" -eq "$want" ] || failures=$((failures + 1))
}

record pytest-py312        "$PY" -m pytest -p no:cacheprovider
if [ -n "$PY311" ]; then
  record pytest-py311      "$PY311" -m pytest -p no:cacheprovider
fi
record coverage            "$PY" -m pytest -p no:cacheprovider -q --cov=agent_eval_harness \
                             --cov-report=term-missing --cov-fail-under=85
record ruff-lint           "$PY" -m ruff check .
record ruff-format         "$PY" -m ruff format --check .
record mypy-strict         "$PY" -m mypy
record bandit              "$PY" -m bandit -c pyproject.toml -r src
record secret-scan         "$PY" scripts/scan_secrets.py
record colour-contrast     "$PY" scripts/check_contrast.py
record pip-audit           "$PY" -m pip_audit -r requirements/ci.txt --require-hashes \
                             --disable-pip --progress-spinner off
record suites-verify       env PYTHONPATH=src "$PY" -m agent_eval_harness.cli suites verify
record suites-list         env PYTHONPATH=src "$PY" -m agent_eval_harness.cli suites list

# Clean install from the source tree into a throwaway virtualenv, then the CLI.
TMP="$(mktemp -d)"
record clean-install       "$PY" -m venv "$TMP/venv"
record pip-install         "$TMP/venv/bin/python" -m pip install --quiet .
record cli-version         "$TMP/venv/bin/agent-eval" --version
record cli-help            "$TMP/venv/bin/agent-eval" --help
record cli-gate-help       "$TMP/venv/bin/agent-eval" gate --help
rm -rf -- "${TMP:?}/venv"
rmdir -- "$TMP"

# The committed baseline gates fresh runs: no-op passes (0), regression blocks (1).
RUNS="$(mktemp -d)"
record gate-run-noop       env PYTHONPATH=src "$PY" -m agent_eval_harness.cli run \
                             configs/gate-noop.yaml --output "$RUNS/noop" --quiet
record gate-noop-committed env PYTHONPATH=src "$PY" -m agent_eval_harness.cli gate \
                             --baseline baselines/baseline.json --run-dir "$RUNS/noop" \
                             --config candidate
record gate-run-regressed  env PYTHONPATH=src "$PY" -m agent_eval_harness.cli run \
                             configs/gate-regressed.yaml --output "$RUNS/regressed" --quiet
EXPECT=1 record gate-regressed-committed env PYTHONPATH=src "$PY" -m agent_eval_harness.cli gate \
                             --baseline baselines/baseline.json --run-dir "$RUNS/regressed" \
                             --config candidate
rm -rf -- "${RUNS:?}/noop" "${RUNS:?}/regressed"
rmdir -- "$RUNS"

echo "failures: $failures"
[ "$failures" -eq 0 ]
