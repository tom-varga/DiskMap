# Recipes go through `uv run` so they work in any shell, with or without the
# venv activated, and in CI where nothing is activated at all.
UV := uv run

.DEFAULT_GOAL := help

.PHONY: help install test lint fmt fmt-check type ci hooks cert clean

help:
	@echo "diskmap developer targets (run 'uv sync' first):"
	@echo "  make ci          - lint + format-check + type + test, same as GitHub Actions"
	@echo "  make test        - pytest"
	@echo "  make lint        - ruff check (style, likely bugs, docstrings)"
	@echo "  make fmt         - ruff format + import ordering (rewrites files)"
	@echo "  make fmt-check   - ruff format --check (no rewrites; what CI runs)"
	@echo "  make type        - mypy"
	@echo "  make install     - uv sync (app + dev tools)"
	@echo "  make hooks       - install the pre-commit git hooks (run once per clone)"
	@echo "  make cert        - create the local code-signing identity (once per Mac)"
	@echo "  make clean       - remove caches and build artifacts"

install:  ## Sync the venv with pyproject (including dev tools)
	uv sync

test:  ## Run the test suite
	$(UV) pytest

lint:  ## Check style and likely bugs (ruff)
	$(UV) ruff check src tests

fmt:  ## Reformat the code (ruff format + import ordering)
	$(UV) ruff format src tests
	$(UV) ruff check --fix --select I src tests

fmt-check:  ## Verify formatting without changing files
	$(UV) ruff format --check src tests

type:  ## Type-check (mypy)
	$(UV) mypy

ci: lint fmt-check type test  ## Everything CI runs, in the same order
	@echo "\nAll checks passed."

hooks:  ## Install the pre-commit git hooks
	$(UV) pre-commit install

cert:  ## Create the self-signed code-signing identity that keeps Full Disk Access across rebuilds
	packaging/make_cert.sh

clean:  ## Remove caches and build artifacts
	rm -rf .pytest_cache .ruff_cache .mypy_cache dist build
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
