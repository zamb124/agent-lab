.PHONY: test test-until-fail test-all test-static test-up test-down test-reset test-cov test-cov-all test-cov-report test-unit test-network test-ui test-ui-chat test-ui-doc test-ui-components test-ui-kit test-ui-kit-playwright test-ui-kit-doc ui ui-doc test-frontend-core test-frontend-core-canon test-frontend-core-unit test-frontend-core-browser test-profile check-strict-agent-architecture check-wider-repo-strictness test-observability

# Дефолт — по ресурсам машины: scripts.testing.stack.default_pytest_workers
# (min(10, cpu//3 под coverage иначе cpu//2, ram_gb//4), минимум 2).
# Явный WORKERS=N / env переопределяет;
# WORKERS=auto резолвится в то же число, что и в stack.resolve_pytest_workers.
_WORKERS_RESOURCE_DEFAULT = $(shell TEST_COVERAGE=$(TEST_COVERAGE) uv run python -c "from scripts.testing.stack import default_pytest_workers; print(default_pytest_workers())")
ifeq ($(WORKERS),auto)
override WORKERS := $(_WORKERS_RESOURCE_DEFAULT)
else
WORKERS ?= $(_WORKERS_RESOURCE_DEFAULT)
endif
DB_PROFILE ?= 1
PYTEST_WORKERS_PROFILE ?= 1
TEST_COVERAGE ?= 1
PYTEST_COMMAND_TIMEOUT_SECONDS ?= 5400
PYTEST_MAX_WORKER_RESTART ?= 4
# Инерционные connect-RST/timeout под CPU-всплесками dev-машины гасятся одним
# немедленным повтором в том же воркере; детерминированные баги падают дважды.
PYTEST_RERUNS ?= 1
PYTEST_RERUNS_DELAY ?= 1
RUN_UI_IN_TEST ?= 0
DOCKER_COMPOSE_PULL ?= missing
DOCKER_COMPOSE_ENV_FILE ?= .env.test-compose-images
PYTHON_CHECK_PATHS ?= apps core
RUFF_CHECK_ARGS ?= $(PYTHON_CHECK_PATHS)
BASEDPYRIGHT_CHECK_ARGS ?= --level warning --warnings $(PYTHON_CHECK_PATHS)

# E2E UI (pytest + Playwright) — browser.
_PYTEST_IGNORE_UI := --ignore=tests/ui

# Все тесты параллельны: xdist_group/сериализация запрещены (testing.mdc § Параллельный прогон).
_PYTEST_XDIST = -n $(WORKERS) --max-worker-restart=$(PYTEST_MAX_WORKER_RESTART) --reruns $(PYTEST_RERUNS) --reruns-delay $(PYTEST_RERUNS_DELAY)

# Coverage (default-on): TEST_COVERAGE=0 make test
COV_RUN_ID := $(if $(filter 1,$(TEST_COVERAGE)),$(shell date +%Y%m%dT%H%M%S),)
ifeq ($(TEST_COVERAGE),1)
# --cov-report= глушит дефолтный term-dump pytest-cov (все файлы).
# Итоговый terminal report (top-20 worst files) печатает scripts/testing/coverage_report.py.
_COV_ARGS := --cov=apps --cov=core --cov-report=
_COV_ARGS_APPEND := --cov=apps --cov=core --cov-append --cov-report=
else
_COV_ARGS :=
_COV_ARGS_APPEND :=
endif

test-static:
	@echo "Preflight: зачистка stale pytest/granian/taskiq процессов..."
	@uv run python -m scripts.testing.stack cleanup
	@$(MAKE) --no-print-directory _lint-py
	@uv run python -m scripts.gates --suite static
	@uv run pytest -q tests/core/ai/test_platform_model_scoring_fixtures.py

check-strict-agent-architecture:
	@uv run python -m scripts.gates.backend.strict_agent_architecture

check-wider-repo-strictness:
	@uv run python -m scripts.gates.backend.wider_repo_strictness

AGENT_ACCESS_TESTS := \
    tests/sdk/codex_mcp_pilot.py tests/sdk/desktop_mcp_pilot.py tests/sdk/client_oauth_pilot.py tests/sdk/test_*.py tests/capabilities/test_action_engine.py tests/capabilities/test_wiki_capabilities.py \
    tests/flows/services/test_tool_definition_builder.py tests/flows/api/test_company_assistant.py \
    tests/capabilities/test_sandbox_exec_services.py::test_builtin_ids_match_the_executable_catalog \
    tests/capabilities/test_sandbox_exec_services.py::test_capability_manifest_and_docs_are_served_by_gateway \
    tests/capabilities/test_sandbox_exec_services.py::test_all_manifest_capabilities_have_sdk_methods_in_every_language \
    tests/capabilities/test_codegen.py tests/capabilities/test_worktracker_capabilities.py tests/realtime/test_worktracker_commands.py \
    tests/flows/tools/test_capability_routed_tools.py::test_codegen_only_delegates_reviewed_wave_tools \
    tests/realtime/test_flows_commands.py::test_every_flows_operation_has_live_case \
    'tests/realtime/test_flows_commands.py::test_flows_op_ws_rest_identical[flows/flows/create_assistant_requested]' \
    'tests/realtime/test_flows_commands.py::test_flows_op_ws_rest_identical[flows/flows/run_assistant_requested]' \
    'tests/realtime/test_flows_commands.py::test_flows_op_ws_rest_identical[flows/flows/revise_assistant_requested]'

# Native client compatibility requires installed CLIs and an unlocked OS credential store.
.PHONY: test-agent-access
test-agent-access: agent-stores
	@command -v codex >/dev/null && command -v claude >/dev/null && command -v opencode >/dev/null && command -v cursor-agent >/dev/null && command -v copilot >/dev/null || { echo "Install Codex, Claude Code, OpenCode, Copilot CLI and Cursor Agent first"; exit 1; }
	@uv run pytest --collect-only -n0 -qq $(AGENT_ACCESS_TESTS)
	@uv run python -m scripts.build.capabilities --check
	@npm --prefix sdk/typescript run build
	@npm --prefix sdk/typescript test
	@cd desktop && cargo test --locked -p linnex-core mcp_install -- --include-ignored
	@npm run test:core-browser -- --files tests/frontend_core/browser/companion/mcp-connections.spec.ts
	@WORKERS=1 PYTHONUNBUFFERED=1 \
	    uv run python -m scripts.testing.stack up --infra --wait-for-stack \
	    --pytest-after -n0 --reruns 0 -v --tb=short --show-capture=no \
	    $(AGENT_ACCESS_TESTS)
	@uv run python -m scripts.build.wire_types --check --service flows --service crm

# Real speech lane. Install GigaAM v3 and Qwen3-TTS weights on the LitServe host first.
.PHONY: test-sync-voice
test-sync-voice:
	@VOICE__STT__LITSERVE__ENABLED=true VOICE__TTS__LITSERVE__ENABLED=true \
	    PROVIDER_LITSERVE__INFRA__ENABLED_WORKERS='["embedding","rerank","stt","tts"]' WORKERS=1 \
	    uv run python -m scripts.testing.stack up --infra $(if $(filter 1,$(WAIT_FOR_STACK)),--wait-for-stack) \
	    --pytest-after -n0 --reruns 0 -v --tb=short --show-capture=no \
	    tests/sync/test_employee_call_actions.py tests/sync/test_employee_room.py tests/sync/live_employee_voice.py \
	    tests/sync/test_flow_employee_dispatch.py tests/ui/e2e/live_sync_employee.py tests/ui/e2e/test_sync_calls.py::test_employee_picker_two_tiles_and_removal \
	    tests/core/llm_context/ tests/flows/core/resources/test_llm_context_runtime.py

test-up:
	@WORKERS=$(WORKERS) uv run python -m scripts.testing.stack up --infra $(if $(filter 1,$(WAIT_FOR_STACK)),--wait-for-stack)

.PHONY: _test-infra-up _test-infra-down
_test-infra-up:
	@uv run python -m scripts.testing.ensure_compose_images
	docker-compose -f docker-compose-test.yaml --env-file $(DOCKER_COMPOSE_ENV_FILE) up -d --pull $(DOCKER_COMPOSE_PULL) chromium-test postgres-test redis-test redis-realtime-test centrifugo-test seaweedfs-test seaweedfs-test-ext onlyoffice-documentserver test-a2a-agent livekit-test livekit-egress-test livekit-cli-test loki-test tempo-test alloy-test grafana-test greenmail-test
	@echo "Ожидание готовности сервисов (postgres, redis, redis-realtime, centrifugo, seaweedfs, seaweedfs-ext, onlyoffice, test-a2a-agent, livekit, livekit-egress, livekit-cli, loki, tempo, alloy, grafana, greenmail)..."
	@sleep 7
	@echo "Сброс тестовой БД (TRUNCATE managed таблиц + Redis FLUSHDB)..."
	@uv run python -m scripts.testing.db_reset
	@echo "Накат 0001_initial всех сервисных баз (+ CREATE DATABASE openfga)..."
	@uv run python -m scripts.testing.migrate
	@echo "Старт OpenFGA (после создания БД openfga)..."
	@docker-compose -f docker-compose-test.yaml --env-file $(DOCKER_COMPOSE_ENV_FILE) up -d --pull $(DOCKER_COMPOSE_PULL) openfga-migrate-test openfga-test
	@echo "Bootstrap OpenFGA store + authorization model..."
	@uv run python -m scripts.dev.openfga_env_bootstrap --api-url http://127.0.0.1:9093 --env-path reports/openfga-test.env --timeout-sec 180 --reset-store

# Ручной сброс тестовой БД и Redis без поднятия контейнеров.
test-reset:
	@uv run python -m scripts.testing.db_reset

test-down:
	@uv run python -m scripts.testing.stack down --infra

_test-infra-down:
	docker-compose -f docker-compose-test.yaml --env-file $(DOCKER_COMPOSE_ENV_FILE) stop chromium-test postgres-test redis-test redis-realtime-test centrifugo-test seaweedfs-test seaweedfs-test-ext onlyoffice-documentserver test-a2a-agent livekit-test livekit-egress-test livekit-cli-test loki-test tempo-test alloy-test grafana-test openfga-test greenmail-test

# Запуск unit/API тестов параллельно (без browser тестов)
test-unit: test-up
	@echo "Запуск unit/API тестов в $(WORKERS) воркерах..."
	trap 'uv run python -m scripts.testing.stack down' EXIT; \
	uv run python -m scripts.testing.pytest_with_timeout $(PYTEST_COMMAND_TIMEOUT_SECONDS) uv run pytest tests/ $(_PYTEST_XDIST) \
		$(_PYTEST_IGNORE_UI) \
		-m "not integration and not network"

test-observability: test-up
	@echo "Запуск observability product-metric тестов..."
	trap 'uv run python -m scripts.testing.stack down' EXIT; \
	uv run pytest tests/unit/test_observability_dashboards.py \
		tests/core/tracing/test_operation_log_mirror.py \
		tests/observability/ -q --tb=short && \
	uv run pytest tests/observability/ -m real_taskiq -q --tb=short

# Live-тесты с реальными HTTP-запросами в интернет (маркер network) — вне дефолтного прогона
test-network: test-up
	@echo "Запуск network-тестов (реальные HTTP-запросы в интернет)..."
	trap 'uv run python -m scripts.testing.stack down' EXIT; \
	uv run pytest tests/ -m "network" $(_PYTEST_XDIST) \
		$(_PYTEST_IGNORE_UI)

# E2E UI: pytest + Playwright + фикстуры из tests/fixtures (нужны test-up)
# UI E2E: xdist workers, изоляция company+MockLLM scope (tests/ui/e2e_worker.py).
# Дефолт — по ресурсам машины (stack.default_ui_e2e_workers: min(8, cpu//2,
# ram_gb//3)); воркер держит браузер (~2-3GB RSS). UI_E2E_WORKERS=N — явный
# оверрайд, UI_E2E_WORKERS=auto — то же число, что и дефолт.
_UI_E2E_WORKERS_RESOURCE_DEFAULT = $(shell uv run python -c "from scripts.testing.stack import default_ui_e2e_workers; print(default_ui_e2e_workers())")
ifeq ($(UI_E2E_WORKERS),auto)
override UI_E2E_WORKERS := $(_UI_E2E_WORKERS_RESOURCE_DEFAULT)
else
UI_E2E_WORKERS ?= $(_UI_E2E_WORKERS_RESOURCE_DEFAULT)
endif

test-ui: test-up
	@echo "Запуск E2E UI (pytest tests/ui/e2e, -n$(UI_E2E_WORKERS) --dist=loadfile, default 15s/test)..."
	@rm -rf artifacts/ui-perf
	trap 'uv run python -m scripts.testing.stack down' EXIT; \
	UI_E2E_USE_LVH_ME=1 uv run pytest tests/ui/e2e -n$(UI_E2E_WORKERS) --dist=loadfile -v --timeout=15 \
		--max-worker-restart=$(PYTEST_MAX_WORKER_RESTART) --reruns $(PYTEST_RERUNS) --reruns-delay $(PYTEST_RERUNS_DELAY)
	@echo "UI perf SUMMARY: artifacts/ui-perf/SUMMARY.md"

# Быстрый прогон chat-related UI E2E (flows chat-page, embed autoload, landing drawer)
test-ui-chat: test-up
	@echo "Запуск chat UI E2E (pytest tests/ui/e2e/test_flows_chat_page.py tests/ui/e2e/test_embed_autoload_browser.py tests/ui/e2e/test_landing_demo_chat_drawer.py)..."
	@rm -rf artifacts/ui-perf
	trap 'uv run python -m scripts.testing.stack down' EXIT; \
	UI_E2E_USE_LVH_ME=1 uv run pytest tests/ui/e2e/test_flows_chat_page.py tests/ui/e2e/test_embed_autoload_browser.py tests/ui/e2e/test_landing_demo_chat_drawer.py -n$(UI_E2E_WORKERS) --dist=loadfile -v --timeout=15 \
		--max-worker-restart=$(PYTEST_MAX_WORKER_RESTART) --reruns $(PYTEST_RERUNS) --reruns-delay $(PYTEST_RERUNS_DELAY)
	@echo "UI perf SUMMARY: artifacts/ui-perf/SUMMARY.md"

# E2E UI + статическая документация (README в docs/scenarios из scenario_doc)
test-ui-doc: test-ui
	@echo "Сборка documentation-dist после UI-тестов..."
	@$(MAKE) doc

# Все источники снимков портала за один сеанс pytest. Внешние проверки
# каталога MCP не относятся к подготовке данных для UI-инструкций.
.PHONY: doc-screenshots
doc-screenshots: test-up
	trap 'uv run python -m scripts.testing.stack down' EXIT; \
	UI_E2E_USE_LVH_ME=1 UI_SCENARIO_DOCS=1 UI_KIT_DOCS=1 MCP_CATALOG__MAX_VERIFY_PER_CRAWL=0 \
	uv run pytest tests/ui/desktop tests/ui/e2e tests/ui/design-system/components/*/playwright.spec.py \
		--import-mode=importlib -m 'scenario or ui_component' -n$(UI_E2E_WORKERS) --dist=loadfile --timeout=150 \
		--max-worker-restart=$(PYTEST_MAX_WORKER_RESTART) --reruns $(PYTEST_RERUNS) --reruns-delay $(PYTEST_RERUNS_DELAY) -v
	@$(MAKE) doc

# Opt-in: asyncio loop slow callbacks + FileLock waits (PLATFORM_TEST_PROFILE_RUNTIME).
test-profile: test-up
	@echo "Runtime profile: FileLock + event loop (отчёт /tmp/platform_test_runtime_profile_merged.json)..."
	trap 'uv run python -m scripts.testing.stack down' EXIT; \
	PLATFORM_TEST_PROFILE_RUNTIME=1 uv run pytest tests/ $(_PYTEST_XDIST) \
		$(_PYTEST_IGNORE_UI) \
		-m "not integration and not network" -q

UI_RUN := uv run python -m scripts.dev.ui_dependencies

# Компонентные Lit-тесты (Web Test Runner, без реального бэкенда)
test-ui-components: runtime-bootstrap
	@echo "Запуск компонентных UI-тестов (npm run test:ui-components)..."
	$(UI_RUN) npm run test:ui-components

# ==============================================================================
# Frontend core: трёхслойная проверка фундамента event-архитектуры.
#   Layer 1 — статический канон (regex по core/frontend/static/lib/**) — секунды.
#   Layer 2 — pure-node unit (Vitest + MSW + MockWebSocket) — секунды.
#   Layer 3 — браузерные тесты (Web Test Runner + Playwright Chromium) — десятки секунд.
# Каждый следующий слой стартует только если предыдущий зелёный.
# Полный test-frontend-core — обязательная зависимость make test (fail-fast).
# ==============================================================================

test-frontend-core-canon:
	@echo "Layer 1/3: канон core/frontend (regex)..."
	@uv run python -m scripts.gates.frontend.core_frontend_canon

test-frontend-core-unit: runtime-bootstrap
	@echo "Layer 2/3: pure-node unit (Vitest)..."
	@$(UI_RUN) node --test tests/scripts/publish-ui.test.ts
	@if [ "$(TEST_COVERAGE)" = "1" ]; then \
		test -n "$(COV_RUN_ID)"; \
		mkdir -p reports/coverage/$(COV_RUN_ID)/js; \
		$(UI_RUN) npm run test:core-unit -- \
			--coverage.reportsDirectory=reports/coverage/$(COV_RUN_ID)/js \
			--coverage.reporter=text --coverage.reporter=lcov --coverage.reporter=html; \
	else \
		$(UI_RUN) npm run test:core-unit:fast; \
	fi

test-frontend-core-browser: runtime-bootstrap
	@echo "Layer 3/3: браузерные тесты (Web Test Runner + Playwright)..."
	@$(UI_RUN) npm run test:core-browser

# Статические SEO-артефакты: blog/*.md → seo-dist/ (страницы постов, index.json, feed.xml).
seo-build:
	@echo "seo-build: blog/*.md → seo-dist/"
	@uv run python -m scripts.seo.blog_build

# Сборка UI-бандлов: esbuild per-app → apps/<svc>/ui-dist/ (index.js + hashed chunks + ассеты).
ui-build: runtime-bootstrap seo-build
	@echo "ui-build: esbuild bundles → ui-dist/"
	@$(UI_RUN) npm run build:ui

# Регенерация wire-типов из OpenAPI-моделей сервисов → lib/events/wire/*.gen.ts
wire-types:
	@uv run python -m scripts.build.wire_types

# Проверка типов интерфейса.
ui-typecheck: runtime-bootstrap
	@$(UI_RUN) npm run typecheck:ui

# Dev watch: пересборка бандлов на изменение (параллельно с make app).
ui-watch: runtime-bootstrap
	@$(UI_RUN) npm run watch:ui

# Единая локальная проверка UI: сборка + typecheck + канон + core frontend (canon/unit/browser incl. UI Kit L1).
ui: ui-build lint-ts test-frontend-core
	@echo "ui: OK"

# UI + Playwright L2 doc scenarios (нужен test-up) + regenerate docs/scenarios/platform/ui-kit/**
ui-doc: ui test-ui-kit-doc
	@echo "ui-doc: OK"

test-ui-kit: runtime-bootstrap
	@echo "UI Kit L1: design-system contract specs (Web Test Runner)..."
	@$(UI_RUN) npm run test:ui-kit

test-ui-kit-playwright: test-up
	@echo "UI Kit L2: Playwright component doc scenarios..."
	@trap 'uv run python -m scripts.testing.stack down' EXIT; \
	uv run pytest tests/ui/design-system/components/*/playwright.spec.py -v -m ui_component --import-mode=importlib

test-ui-kit-doc: test-ui-kit-playwright
	@echo "UI Kit: regenerate docs/scenarios/platform/ui-kit/**"
	@uv run python -m scripts.docs.ui_kit_docs

test-frontend-core: test-frontend-core-canon test-frontend-core-unit test-frontend-core-browser
	@echo "core/frontend: 3/3 OK"

# Полный запуск: Python static -> фундамент UI -> unit параллельно -> retry упавших -> browser
.PHONY: test-sandbox-tools
test-sandbox-tools:
	@WORKERS=1 PYTHONUNBUFFERED=1 \
	    uv run python -m scripts.testing.stack up --infra --wait-for-stack \
	    --pytest-after -n0 --reruns 0 --maxfail=0 -v --tb=short --show-capture=no --import-mode=importlib \
	    tests/flows/api/test_platform_assistant_skills.py::test_platform_assistant_skill_load_docs_viz_and_depends_on \
	    tests/flows/tools/test_capability_routed_tools.py::test_sandbox_codegen_tool_via_gateway \
	    tests/sandbox/test_kata_publication.py tests/sandbox/test_tool_matrix.py \
	    --junitxml=.sandbox-cache/sandbox-tools.xml
	@uv run python -m scripts.testing.sandbox_coverage .sandbox-cache/sandbox-tools.xml

.PHONY: test-sandbox-rust
test-sandbox-rust:
	@uv run python -m scripts.build.capabilities --check
	@cd apps/sandbox && cargo test --locked --workspace

test: test-sandbox-rust
	@$(MAKE) --no-print-directory test-static
	@$(MAKE) --no-print-directory runtime-bootstrap
	@$(MAKE) --no-print-directory test-frontend-core TEST_COVERAGE=$(TEST_COVERAGE) COV_RUN_ID=$(COV_RUN_ID)
	@$(MAKE) --no-print-directory test-up
	@echo "=== 1/4 Запуск unit/API тестов в $(WORKERS) воркерах ==="
	@set +e; \
	trap 'uv run python -m scripts.testing.stack down' EXIT; \
	export LOGGING__LEVEL=WARNING; \
	if [ "$(DB_PROFILE)" = "1" ]; then \
		echo "=== DB profile: reset pg_stat_statements ==="; \
		uv run python -m scripts.testing.db_profile reset; \
	fi; \
	PROFILE_RUN_ID=""; \
	if [ "$(DB_PROFILE)" = "1" ] || [ "$(PYTEST_WORKERS_PROFILE)" = "1" ]; then \
		PROFILE_RUN_ID=$$(date +%Y%m%dT%H%M%S); \
		mkdir -p reports/pytest_workers_profile/$$PROFILE_RUN_ID; \
	fi; \
	if [ "$(TEST_COVERAGE)" = "1" ]; then \
		echo "=== Test coverage: reset (run $(COV_RUN_ID)) ==="; \
		uv run python -m scripts.testing.coverage_report reset --run-id $(COV_RUN_ID) --workers $(WORKERS); \
		export COVERAGE_FILE=reports/coverage/$(COV_RUN_ID)/.coverage; \
	fi; \
	phase1_rc=0; \
	phase2_rc=0; \
	phase3_rc=0; \
	rm -f .pytest_cache/v/cache/lastfailed; \
	JUNIT_XML_ARG=""; \
	if [ "$(PYTEST_WORKERS_PROFILE)" = "1" ]; then \
		JUNIT_XML_ARG="--junitxml=reports/pytest_workers_profile/$$PROFILE_RUN_ID/junit.xml"; \
	fi; \
	uv run python -m scripts.testing.pytest_with_timeout $(PYTEST_COMMAND_TIMEOUT_SECONDS) uv run pytest tests/ $(_PYTEST_XDIST) \
		$$JUNIT_XML_ARG \
		$(_PYTEST_IGNORE_UI) \
		$(_COV_ARGS) \
		-m "not integration and not network"; \
	phase1_rc=$$?; \
	if [ $$phase1_rc -eq 130 ]; then \
		echo "Прервано SIGINT — профили, retry и coverage пропускаем"; \
		exit 130; \
	fi; \
	if [ "$(DB_PROFILE)" = "1" ]; then \
		echo ""; \
		echo "=== DB profile: collect + report (phase 1) ==="; \
		uv run python -m scripts.testing.db_profile collect --run-id $$PROFILE_RUN_ID; \
		uv run python -m scripts.testing.db_profile report --run-id $$PROFILE_RUN_ID; \
		echo "DB profile: terminal summary above; HTML reports/db_test_profile/latest/report.html"; \
	fi; \
	if [ "$(PYTEST_WORKERS_PROFILE)" = "1" ]; then \
		echo ""; \
		echo "=== Pytest workers profile: collect + report (phase 1) ==="; \
		uv run python -m scripts.testing.pytest_workers_profile collect --run-id $$PROFILE_RUN_ID \
			--workers $(WORKERS) --exit-code $$phase1_rc; \
		uv run python -m scripts.testing.pytest_workers_profile report --run-id $$PROFILE_RUN_ID; \
		echo "Pytest workers profile: terminal summary above; HTML reports/pytest_workers_profile/latest/report.html"; \
	fi; \
	if [ $$phase1_rc -ne 0 ] && [ $$phase1_rc -ne 1 ]; then \
		echo ""; \
		echo "=== phase 1 завершилась инфраструктурной ошибкой pytest (rc=$$phase1_rc): тесты не исполнялись, retry бессмысленен — прогон красный ==="; \
		exit $$phase1_rc; \
	fi; \
	if [ $$phase1_rc -ne 0 ]; then \
		echo ""; \
		echo "=== 2/4 Догон не сыгранных тестов (параллельно) ==="; \
		uv run python -m scripts.testing.pytest_notrun --junit reports/pytest_workers_profile/$$PROFILE_RUN_ID/junit.xml \
			--timeout $(PYTEST_COMMAND_TIMEOUT_SECONDS) -- -n $(WORKERS) --max-worker-restart=$(PYTEST_MAX_WORKER_RESTART) \
			--reruns $(PYTEST_RERUNS) --reruns-delay $(PYTEST_RERUNS_DELAY) \
			$(_PYTEST_IGNORE_UI) \
			$(_COV_ARGS_APPEND) \
			-m "not integration and not network"; \
		notrun_rc=$$?; \
		if [ $$notrun_rc -eq 130 ]; then \
			exit 130; \
		fi; \
		echo ""; \
		echo "=== 3/4 Перезапуск упавших тестов (без параллелизации) ==="; \
			uv run python -m scripts.testing.pytest_lastfailed --timeout $(PYTEST_COMMAND_TIMEOUT_SECONDS) -- -n 1 --max-worker-restart=$(PYTEST_MAX_WORKER_RESTART) \
				$(_PYTEST_IGNORE_UI) \
				$(_COV_ARGS_APPEND) \
				-m "not integration and not network" -v; \
		phase2_rc=$$?; \
		if [ $$phase2_rc -eq 130 ]; then \
			exit 130; \
		fi; \
		if [ $$notrun_rc -ne 0 ]; then \
			phase2_rc=$$notrun_rc; \
		fi; \
		if [ $$phase2_rc -eq 0 ]; then \
			phase1_rc=0; \
		fi; \
	else \
		echo ""; \
		echo "=== 2/4 Перезапуск упавших тестов пропущен: первая фаза зелёная ==="; \
	fi; \
	if [ "$(RUN_UI_IN_TEST)" = "1" ]; then \
		echo ""; \
		echo "=== 3/4 Запуск E2E UI (pytest tests/ui/e2e) ==="; \
		uv run pytest tests/ui/e2e -v --timeout=15 $(_COV_ARGS_APPEND); \
		phase3_rc=$$?; \
	if [ $$phase3_rc -eq 130 ]; then \
		exit 130; \
	fi; \
	fi; \
	if [ "$(TEST_COVERAGE)" = "1" ]; then \
		echo ""; \
		echo "=== Test coverage: report (run $(COV_RUN_ID)) ==="; \
		uv run python -m scripts.testing.coverage_report report --run-id $(COV_RUN_ID); \
	fi; \
	if [ $$phase1_rc -ne 0 ] || [ $$phase2_rc -ne 0 ] || [ $$phase3_rc -ne 0 ]; then \
		exit 1; \
	fi

# Как make test до phase 1 pytest, но -x: останов на первом FAILED/ERROR без retry и phase 4.
test-until-fail:
	@$(MAKE) --no-print-directory test-static
	@$(MAKE) --no-print-directory runtime-bootstrap
	@$(MAKE) --no-print-directory test-frontend-core
	@$(MAKE) --no-print-directory test-up
	@echo "=== pytest phase 1 (exit on first failure, -x) ==="
	@rm -f .pytest_cache/v/cache/lastfailed
	@trap 'uv run python -m scripts.testing.stack down' EXIT; \
	export LOGGING__LEVEL=WARNING; \
	uv run python -m scripts.testing.pytest_with_timeout $(PYTEST_COMMAND_TIMEOUT_SECONDS) uv run pytest tests/ $(_PYTEST_XDIST) \
		-x -v --tb=short \
		$(_PYTEST_IGNORE_UI) \
		-m "not integration and not network"

test-all:
	@$(MAKE) --no-print-directory test-static
	@$(MAKE) --no-print-directory test-frontend-core
	@$(MAKE) --no-print-directory test-up
	@echo "=== 1/4 Запуск всех unit/API тестов в $(WORKERS) воркерах ==="
	@set +e; \
	trap 'uv run python -m scripts.testing.stack down' EXIT; \
	export LOGGING__LEVEL=WARNING; \
	phase1_rc=0; \
	phase2_rc=0; \
	phase3_rc=0; \
	rm -f .pytest_cache/v/cache/lastfailed; \
	uv run python -m scripts.testing.pytest_with_timeout $(PYTEST_COMMAND_TIMEOUT_SECONDS) uv run pytest tests/ $(_PYTEST_XDIST) \
		$(_PYTEST_IGNORE_UI); \
	phase1_rc=$$?; \
	if [ $$phase1_rc -eq 130 ]; then \
		echo "Прервано SIGINT — профили, retry и coverage пропускаем"; \
		exit 130; \
	fi; \
	if [ $$phase1_rc -ne 0 ]; then \
		echo ""; \
		echo "=== 2/4 Перезапуск упавших тестов (без параллелизации) ==="; \
			uv run python -m scripts.testing.pytest_lastfailed --timeout $(PYTEST_COMMAND_TIMEOUT_SECONDS) -- -n 1 --max-worker-restart=$(PYTEST_MAX_WORKER_RESTART) \
				$(_PYTEST_IGNORE_UI) -v; \
		phase2_rc=$$?; \
		if [ $$phase2_rc -eq 130 ]; then \
			exit 130; \
		fi; \
		if [ $$phase2_rc -eq 0 ]; then \
			phase1_rc=0; \
		fi; \
	else \
		echo ""; \
		echo "=== 2/4 Перезапуск упавших тестов пропущен: первая фаза зелёная ==="; \
	fi; \
	echo ""; \
	echo "=== 3/3 Запуск E2E UI (pytest tests/ui/e2e) ==="; \
	uv run pytest tests/ui/e2e -v --timeout=15; \
	phase3_rc=$$?; \
	if [ $$phase3_rc -eq 130 ]; then \
		exit 130; \
	fi; \
	if [ $$phase1_rc -ne 0 ] || [ $$phase2_rc -ne 0 ] || [ $$phase3_rc -ne 0 ]; then \
		exit 1; \
	fi

test-cov: test-up
	@echo "Запуск тестов с покрытием в $(WORKERS) воркерах (без browser)..."
	trap 'uv run python -m scripts.testing.stack down' EXIT; \
	uv run python -m scripts.testing.pytest_with_timeout $(PYTEST_COMMAND_TIMEOUT_SECONDS) uv run pytest tests/ $(_PYTEST_XDIST) \
		$(_PYTEST_IGNORE_UI) \
		-m "not integration and not network" \
		--cov=apps --cov=core --cov-report= --cov-report=html:htmlcov
	@uv run python -m scripts.testing.coverage_report term

test-cov-all: test-up
	@echo "Запуск всех тестов с покрытием..."
	trap 'uv run python -m scripts.testing.stack down' EXIT; \
	uv run python -m scripts.testing.pytest_with_timeout $(PYTEST_COMMAND_TIMEOUT_SECONDS) uv run pytest tests/ $(_PYTEST_XDIST) \
		$(_PYTEST_IGNORE_UI) \
		--cov=apps --cov=core --cov-report= --cov-report=html:htmlcov && \
	uv run pytest tests/ui/e2e -v --timeout=15 \
		--cov=apps --cov=core --cov-append --cov-report= --cov-report=html:htmlcov
	@uv run python -m scripts.testing.coverage_report term

test-cov-report:
	@echo "Генерация HTML отчета покрытия..."
	uv run coverage html
	@uv run python -m scripts.testing.coverage_report term
	@echo "Отчет сохранен в htmlcov/index.html"

# LLM context layer: unit + adapter + flows wiring + e2e (MockLLM only)
test-llm-context: test-up
	@echo "Запуск LLM context layer coverage suite..."
	trap 'uv run python -m scripts.testing.stack down' EXIT; \
	uv run pytest \
		tests/core/llm_context \
		tests/core/clients/llm/test_context_layer.py \
		tests/core/rag/test_llm_context_memory_store.py \
		tests/core/rag/test_llm_context_source.py \
		tests/flows/core/resources/test_llm_context_memory.py \
		tests/flows/core/resources/test_llm_context_rag.py \
		tests/flows/core/resources/test_llm_context_resource.py \
		tests/flows/core/resources/test_llm_context_runtime.py \
		tests/flows/core/llm_nodes/test_llm_context_config.py \
		tests/flows/core/llm_nodes/test_llm_context_wiring.py \
		tests/flows/e2e/llm_context \
		-q --tb=short
