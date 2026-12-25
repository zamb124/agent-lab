.PHONY: test tests _run-tests test-up test-down

# One prerequisite even for make -j test tests. ONLY is data, never a shell command.
test tests: _run-tests

_run-tests: export PATH := $(PATH):$(PLATFORM_RUNTIME_DIR)/test-clients/node_modules/.bin
_run-tests:
	@uv run python -m scripts.testing.run

TEST_COVERAGE ?= 1
DOCKER_COMPOSE_PULL ?= missing
DOCKER_COMPOSE_ENV_FILE ?= .env.test-compose-images

.PHONY: _test-browsers
_test-browsers:
	@uv run python -m playwright install chromium webkit

test-up: _test-browsers
	@TEST_COVERAGE=$(TEST_COVERAGE) uv run python -m scripts.testing.stack up --infra $(if $(filter 1,$(WAIT_FOR_STACK)),--wait-for-stack)

_TEST_COMPOSE = uv run python -m scripts.testing.docker_engine -f docker-compose-test.yaml --env-file $(DOCKER_COMPOSE_ENV_FILE)
_TEST_SERVICES := chromium-test postgres-test redis-test redis-realtime-test centrifugo-test seaweedfs-test seaweedfs-test-ext onlyoffice-documentserver test-a2a-agent livekit-test livekit-egress-test livekit-cli-test loki-test tempo-test alloy-test grafana-test greenmail-test
.PHONY: _test-infra-up _test-infra-down
_test-infra-up:
	@uv run python -m scripts.testing.ensure_compose_images
	$(_TEST_COMPOSE) up -d --wait --wait-timeout 240 --pull $(DOCKER_COMPOSE_PULL) $(_TEST_SERVICES)
	@echo "Сброс тестовой БД (TRUNCATE managed таблиц + Redis FLUSHDB)..."
	@uv run python -m scripts.testing.db_reset
	@echo "Накат 0001_initial всех сервисных баз (+ CREATE DATABASE openfga)..."
	@uv run python -m scripts.testing.migrate
	@echo "Старт OpenFGA (после создания БД openfga)..."
	@$(_TEST_COMPOSE) up -d --pull $(DOCKER_COMPOSE_PULL) openfga-migrate-test openfga-test
	@echo "Bootstrap OpenFGA store + authorization model..."
	@uv run python -m scripts.dev.openfga_env_bootstrap --api-url http://127.0.0.1:9093 --env-path reports/openfga-test.env --timeout-sec 180 --reset-store

test-down:
	@uv run python -m scripts.testing.stack down --infra

_test-infra-down:
	$(_TEST_COMPOSE) stop $(_TEST_SERVICES) openfga-test

# Все источники снимков портала за один сеанс pytest. Внешние проверки
# каталога MCP не относятся к подготовке данных для UI-инструкций.
.PHONY: doc-screenshots
doc-screenshots: test-up
	trap 'uv run python -m scripts.testing.stack down' EXIT; \
	workers=$$(uv run python -c 'from scripts.testing.stack import resolve_pytest_workers; print(resolve_pytest_workers(ui=True))') || exit 1; \
	UI_SCENARIO_DOCS=1 UI_KIT_DOCS=1 MCP_CATALOG__MAX_VERIFY_PER_CRAWL=0 \
	uv run pytest tests/ui/desktop tests/ui/e2e tests/ui/design-system/components/*/playwright.spec.py \
		-m 'scenario or ui_component' -n "$$workers" --dist=load --timeout=150 \
		--max-worker-restart=4 --reruns 0 -v
	@$(MAKE) doc

UI_RUN := uv run python -m scripts.dev.ui_dependencies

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

ui:
	@$(MAKE) --no-print-directory test ONLY=web

ui-doc:
	@PUBLISH_UI_GUIDES=1 UI_KIT_DOCS=1 $(MAKE) --no-print-directory test ONLY=kit
	@uv run python -m scripts.docs.ui_kit_docs

.PHONY: _sandbox-capabilities
_sandbox-capabilities:
	@uv run python -m scripts.build.capabilities --check
