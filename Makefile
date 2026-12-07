# Developer shortcuts. Every target runs offline and spends nothing.
#
#   make install                 create .venv and install the locked set
#   make lint VENV=~/.venvs/x    use another existing virtualenv instead of .venv

PYTHON ?= python3
VENV ?= .venv
PY := $(VENV)/bin/python
# Run the CLI from src/ so the targets work with or without the package installed.
AEH := PYTHONPATH=src $(PY) -m agent_eval_harness.cli
DEMO_OUT ?= runs/demo
REPS ?= 1000

.DEFAULT_GOAL := help
.PHONY: help install lint format-check type security test cov demo dashboard clean

help: ## Show this help
	@echo "Usage: make <target> [PYTHON=python3] [VENV=.venv] [DEMO_OUT=runs/demo] [REPS=1000]"
	@awk 'BEGIN {FS = ":.*## "} /^[a-zA-Z_-]+:.*## / {printf "  %-14s %s\n", $$1, $$2}' $(MAKEFILE_LIST)

install: ## Create the venv (VENV) with PYTHON, install the hash-locked dev set and the package
	$(PYTHON) -m venv $(VENV)
	$(PY) -m pip install --require-hashes -r requirements/ci.txt
	$(PY) -m pip install --no-deps -e .

lint: ## Ruff lint (whole repository)
	$(PY) -m ruff check .

format-check: ## Ruff format check (whole repository, also run in CI)
	$(PY) -m ruff format --check .

type: ## Mypy, strict, settings from pyproject.toml
	$(PY) -m mypy

security: ## Secret scan, dashboard contrast, bandit and pip-audit of the locked requirements
	$(PY) scripts/scan_secrets.py
	$(PY) scripts/check_contrast.py
	$(PY) -m bandit -c pyproject.toml -r src
	$(PY) -m pip_audit -r requirements/ci.txt --require-hashes --disable-pip --progress-spinner off

test: ## Run the tests
	$(PY) -m pytest

cov: ## Tests with coverage (fails under 85%), terminal and htmlcov/ reports
	$(PY) -m pytest --cov=agent_eval_harness --cov-report=term-missing --cov-report=html \
		--cov-fail-under=85

demo: ## Offline end-to-end demo into DEMO_OUT (fixtures only, no network, no spend)
	$(AEH) demo --out $(DEMO_OUT) --reps $(REPS)

dashboard: ## Rebuild DEMO_OUT/dashboard.html (runs the demo first if needed)
	@test -f $(DEMO_OUT)/fixtures/report.json || $(MAKE) demo
	$(AEH) dashboard --report $(DEMO_OUT)/fixtures/report.json \
		--gate "no-op change, new seed=$(DEMO_OUT)/gate-noop.decision.json" \
		--gate "planted 10-point regression=$(DEMO_OUT)/gate-regressed.decision.json" \
		--out $(DEMO_OUT)/dashboard.html
	@echo "Open $(DEMO_OUT)/dashboard.html in a browser."

# Removes only rebuildable build and cache files. runs/ is kept on purpose: a live
# run there may have cost money to produce. Delete it by hand if you mean to.
clean: ## Remove build outputs and caches (keeps runs/ and the venv)
	rm -rf build dist *.egg-info src/*.egg-info .pytest_cache .mypy_cache .ruff_cache \
		.hypothesis htmlcov .coverage .coverage.* coverage.xml
	find . -path ./$(VENV) -prune -o -type d -name __pycache__ -prune -exec rm -rf {} +
