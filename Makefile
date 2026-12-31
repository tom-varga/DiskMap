# Recipes go through `uv run` so they work in any shell, with or without the
# venv activated, and in CI where nothing is activated at all.
UV := uv run
APP_NAME := DiskMap
SIGN_ID := DiskMap Local Signing
# The kind of Mac to build for: arm64 (Apple chips) or x86_64 (Intel). An Intel build works on an
# Apple chip too, with Rosetta: it uses an Intel Python, in an environment of its own.
ARCH ?= $(shell uname -m)
ifeq ($(ARCH),$(shell uname -m))
BUILD := uv run --group build
DIST := dist
else
BUILD := UV_PROJECT_ENVIRONMENT=.venv-$(ARCH) uv run --python cpython-3.14-macos-$(ARCH) --group build
DIST := dist/$(ARCH)
endif
DMG := dist/$(APP_NAME)-$(if $(filter arm64,$(ARCH)),Apple-Silicon,Intel).dmg
# Made by `make cert`: a keychain holding only the signing key, and its generated password.
SIGN_DIR := $(HOME)/Library/Application Support/DiskMap/Signing
SIGN_KEYCHAIN := $(SIGN_DIR)/signing.keychain-db

.DEFAULT_GOAL := help

.PHONY: help install test lint fmt fmt-check type ci hooks cert app dmg demo clean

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
	@echo "  make app         - build the standalone macOS app (dist/DiskMap.app)"
	@echo "  make dmg         - package the app as a drag-to-install .dmg"
	@echo "                     (add ARCH=x86_64 to app or dmg for Intel Macs)"
	@echo "  make demo        - open DiskMap on a pretend disk, for screenshots"
	@echo "  make clean       - remove caches and build artifacts"

install:  ## Sync the venv with pyproject (including dev tools)
	uv sync

test:  ## Run the test suite
	$(UV) pytest

lint:  ## Check style and likely bugs (ruff)
	$(UV) ruff check src tests packaging

fmt:  ## Reformat the code (ruff format + import ordering)
	$(UV) ruff format src tests packaging
	$(UV) ruff check --fix --select I src tests packaging

fmt-check:  ## Verify formatting without changing files
	$(UV) ruff format --check src tests packaging

type:  ## Type-check (mypy)
	$(UV) mypy

ci: lint fmt-check type test  ## Everything CI runs, in the same order
	@echo "\nAll checks passed."

hooks:  ## Install the pre-commit git hooks
	$(UV) pre-commit install

cert:  ## Create the self-signed code-signing identity that keeps Full Disk Access across rebuilds
	packaging/make_cert.sh

app:  ## Build the standalone macOS app (dist/DiskMap.app), signed with $(SIGN_ID) if it exists
	$(BUILD) pyinstaller packaging/diskmap.spec --noconfirm --clean --distpath "$(DIST)" --workpath "build/$(ARCH)"
	@if [ -f "$(SIGN_KEYCHAIN)" ]; then \
		security unlock-keychain -p "$$(cat "$(SIGN_DIR)/keychain-password")" "$(SIGN_KEYCHAIN)" && \
		codesign --force --deep --keychain "$(SIGN_KEYCHAIN)" --sign "$(SIGN_ID)" "$(DIST)/$(APP_NAME).app" && \
		echo "\nSigned with \"$(SIGN_ID)\": Full Disk Access survives rebuilds."; \
	else \
		echo "\nSigned ad hoc. Run 'make cert' once so Full Disk Access survives rebuilds."; \
	fi

dmg: app  ## Package the app as a drag-to-install .dmg (dist/DiskMap-*.dmg)
	rm -rf "$(DIST)/.dmg-staging" "$(DMG)"
	mkdir -p "$(DIST)/.dmg-staging"
	cp -R "$(DIST)/$(APP_NAME).app" "$(DIST)/.dmg-staging/"
	ln -s /Applications "$(DIST)/.dmg-staging/Applications"
	@# diskutil replaces `hdiutil create -srcfolder`, which macOS 27 calls deprecated. ULFO
	@# (LZFSE) is smaller than the old UDZO and opens on macOS 10.11 or later.
	diskutil image create from --format ULFO --volumeName "$(APP_NAME)" \
		"$(DIST)/.dmg-staging" "$(DMG)"
	rm -rf "$(DIST)/.dmg-staging"
	@echo "\nCreated $(DMG)"

demo:  ## Open the installed app on a pretend disk with made-up names, for taking screenshots
	$(UV) python packaging/demo_scan.py build/demo
	open -n -a "/Applications/$(APP_NAME).app" --env DISKMAP_SUPPORT_DIR="$(CURDIR)/build/demo"

clean:  ## Remove caches and build artifacts
	rm -rf .pytest_cache .ruff_cache .mypy_cache dist build
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
