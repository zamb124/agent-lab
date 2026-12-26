.PHONY: lint lint-ts lint-file _lint-py

PYTHON_CHECK_PATHS ?= apps core
RUFF_CHECK_ARGS ?= $(PYTHON_CHECK_PATHS)
# Point the Node process at the project interpreter even when PATH contains another Python.
BASEDPYRIGHT = uv run basedpyright --pythonpath "$(or $(UV_PROJECT_ENVIRONMENT),.venv)/bin/python"
BASEDPYRIGHT_CHECK_ARGS ?= --level warning --warnings $(PYTHON_CHECK_PATHS)
LINT_PATH_GOALS := $(filter %.py %.js %.ts %.rs %Cargo.toml %Cargo.lock %rust-toolchain.toml,$(MAKECMDGOALS))

lint:
	@set -e; \
	if [ -n "$(LINT_PATH_GOALS)" ]; then \
		for lint_target in $(LINT_PATH_GOALS); do \
			$(MAKE) --no-print-directory lint-file FILE="$$lint_target"; \
		done; \
	else \
		$(MAKE) --no-print-directory _lint-py lint-ts lint-sandbox lint-router; \
		echo "lint: OK"; \
	fi

.PHONY: lint-sandbox lint-router
lint-sandbox lint-router:
	@cd apps/$(patsubst lint-%,%,$@) && cargo fmt --all --check && cargo clippy --target-dir target/clippy --locked --workspace --all-targets -- -D warnings

lint-ts: ui-typecheck
	@echo "=== lint-ts: gates ==="
	uv run python -m scripts.gates --suite lint_ts

.PHONY: _lint-ruff _lint-python-gates _lint-types
_lint-py: _lint-ruff _lint-python-gates _lint-types

_lint-ruff:
	@echo "=== lint: ruff ==="
	uv run ruff check $(RUFF_CHECK_ARGS)
	uv run ruff check --select TID251 tests sdk scripts deploy

_lint-python-gates:
	@echo "=== lint: gates ==="
	uv run python -m scripts.gates --suite lint

_lint-types:
	@echo "=== lint: basedpyright ==="
	$(BASEDPYRIGHT) $(BASEDPYRIGHT_CHECK_ARGS)

lint-file:
	@test -n "$(FILE)" || (echo "usage: make lint FILE=<path>  или  make lint <path>" >&2; exit 1)
	@test -e "$(FILE)" || (echo "lint: path not found: $(FILE)" >&2; exit 1)
	@case "$(FILE)" in \
		*.py) \
			echo "=== lint-file: ruff ==="; \
			uv run ruff check "$(FILE)"; \
			echo "=== lint-file: basedpyright ==="; \
			$(BASEDPYRIGHT) --level warning --warnings "$(FILE)"; \
			;; \
		apps/router/*.rs|apps/router/Cargo.toml|apps/router/Cargo.lock|apps/router/rust-toolchain.toml|apps/sandbox/*.rs|apps/sandbox/*Cargo.toml|apps/sandbox/Cargo.lock) \
			$(MAKE) --no-print-directory lint-$(word 2,$(subst /, ,$(FILE))); \
			;; \
		*.js|*.ts) \
			$(MAKE) --no-print-directory lint-ts; \
			;; \
		*) \
			echo "lint: unsupported file type: $(FILE)" >&2; \
			echo "lint: поддерживаются .py, .js, .ts и Rust (Sandbox, Router); полная проверка — make lint" >&2; \
			exit 1; \
			;; \
	esac

# Пути после lint: make lint apps/search/db/models.py
$(LINT_PATH_GOALS):
	@:
