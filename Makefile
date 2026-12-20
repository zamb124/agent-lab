.PHONY: help runtime-bootstrap dev dev-up dev-down dev-logs dev-clean dev-seaweedfs-restart dev-bootstrap-postgres openfga-backfill stress lint lint-ts lint-file mcp-branding-seed ui ui-doc sync-example-docs
.PHONY: test-frontend test-rag test-crawl-llm-live
.PHONY: check-ui-canon check-i18n check-i18n-keys check-inline-docs check-ui-factories check-command-rest-mirror check-platform-events-canon check-realtime-canon check-core-frontend-canon check-embed-esm check-events-canon check-logging check-voice-resolver check-speakable-parity check-voice-canon check-field-canon check-rag-post-retrieval-rerank check-company-ai check-files-canon check-tool-tags check-taskiq-canon check-dependency-injection-canon check-a2a-fixtures check-a2a-fixtures-remote build-i18n
.PHONY: clean-i18n-unused base
.PHONY: render-helm-app-conf require-image-tag prod k8s-deploy k8s-template k8s-lint k8s-status k8s-logs k8s-rollback k8s-helm-clear-pending k8s-helm-adopt-orphans k8s-secrets-sync k8s-uninstall k8s-health k8s-backup k8s-restore k8s-reset-databases k8s-decommission-compose k8s-cluster-reset k8s-openfga-bootstrap k8s-openfga-backfill k8s-gpu-sync k8s-gpu-prune

STRESS_NUMERIC_TARGETS := $(shell seq 1 300 2>/dev/null)
STRESS_GOAL_RPS := $(firstword $(filter $(STRESS_NUMERIC_TARGETS),$(MAKECMDGOALS)))
.PHONY: $(STRESS_NUMERIC_TARGETS)

# ============================================================================
# Конфигурация
# ============================================================================

# Базовый образ платформы (используется только при ручных pull/push в Docker Hub)
DOCKER_REGISTRY ?= zambas/repo
DOCKER_PLATFORM ?= linux/amd64

# Helm release
K8S_NAMESPACE ?= platform
K8S_RELEASE ?= agent-lab
HELM_CHART ?= ./deploy/helm/agent-lab
HELM_VALUES ?= $(HELM_CHART)/values.yaml
HELM_VALUES_PROD ?= $(HELM_CHART)/values-prod.yaml
IMAGE_TAG ?=
LITSERVE_IMAGE ?= linnex.cr.cloud.ru/agent-lab-gpu:$(IMAGE_TAG)
# Первый helm install (много образов, StatefulSets, hook миграций) часто >15m.
HELM_WAIT_TIMEOUT ?= 30m
PLATFORM_RUNTIME_DIR ?= $(HOME)/.cache/agent-lab/runtimes
PLATFORM_RUNTIME_BIN := $(PLATFORM_RUNTIME_DIR)/bin
export PLATFORM_RUNTIME_DIR
export PATH := $(PLATFORM_RUNTIME_BIN):$(PATH)
# localhost не должен уходить через HTTP(S)_PROXY окружения (httpx/urllib ходят в прокси даже на 127.0.0.1)
export NO_PROXY := $(NO_PROXY),localhost,127.0.0.1,::1
export no_proxy := $(NO_PROXY)
ifneq ($(wildcard $(PLATFORM_RUNTIME_DIR)/cargo/bin/cargo),)
export CARGO_HOME := $(PLATFORM_RUNTIME_DIR)/cargo
export RUSTUP_HOME := $(PLATFORM_RUNTIME_DIR)/rustup
endif

runtime-bootstrap:
	@uv run python -m scripts.dev.bootstrap_runtimes

# ============================================================================
# Локальная разработка (без Docker для приложения)
# ============================================================================

dev: dev-up

# Development инфраструктура: postgres :54321, redis :63791, SeaweedFS :19001/19011, Chromium CDP :9222
dev-up: runtime-bootstrap
	@echo "Запуск Development окружения (БД/Redis/SeaweedFS/OpenFGA в Docker)..."
	docker-compose -f docker-compose-dev.yaml up -d
	@uv run python -m scripts.db.migrate upgrade
	@echo "Bootstrap OpenFGA store + model → reports/openfga-dev.env..."
	@uv run python -m scripts.dev.openfga_env_bootstrap --api-url http://127.0.0.1:9090 --env-path reports/openfga-dev.env
	@$(MAKE) openfga-backfill
	@echo "Dev окружение запущено (PostgreSQL: 54321, Redis: 63791, SeaweedFS: 19001/19011, OpenFGA: 9090, Chromium CDP: 9222)"

# SQL roster / domain rows → OpenFGA tuples (идемпотентно). Нужен reports/openfga-dev.env.
openfga-backfill:
	@test -f reports/openfga-dev.env || (echo "missing reports/openfga-dev.env — run make dev-up"; exit 1)
	@set -a; . ./reports/openfga-dev.env; set +a; \
	uv run python -m core.authz.backfill_company && \
	uv run python -m core.authz.backfill_groups && \
	uv run python -m core.namespace.authz && \
	uv run python -m apps.flows.authz && \
	uv run python -m apps.crm.authz && \
	uv run python -m apps.office.authz && \
	uv run python -m apps.wiki.authz && \
	uv run python -m apps.stock.authz && \
	uv run python -m apps.sync.authz && \
	uv run python -m apps.worktracker.authz && \
	uv run python -m core.mail.authz && \
	uv run python -m core.datasources.authz.backfill

dev-down:
	@echo "Остановка Development окружения..."
	docker-compose -f docker-compose-dev.yaml down

dev-logs:
	docker-compose -f docker-compose-dev.yaml logs -f

dev-clean:
	@echo "Полная очистка Development окружения (включая volumes)..."
	docker-compose -f docker-compose-dev.yaml down -v

# Перезапуск только SeaweedFS: при RequestTimeTooSkewed (подпись с хоста vs время в контейнере SeaweedFS)
dev-seaweedfs-restart:
	docker-compose -f docker-compose-dev.yaml restart seaweedfs
	@echo "SeaweedFS dev перезапущен. Проверка UTC: date -u и docker exec agentlab_seaweedfs_dev date -u"

# Недостающие БД на старом томе Postgres + накат 0001_initial.
dev-bootstrap-postgres:
	uv run python -m scripts.db.migrate upgrade
	@echo "Postgres dev: ensure databases + миграции через scripts.db.migrate"

stress:
	@SERVICE="$(SERVICE)" PROFILE="$(PROFILE)" URL="$(URL)" TOKEN="$(TOKEN)" RPS="$(or $(RPS),$(STRESS_GOAL_RPS))" RATE="$(RATE)" DURATION="$(DURATION)" PRE_ALLOCATED_VUS="$(PRE_ALLOCATED_VUS)" MAX_VUS="$(MAX_VUS)" STRESS_USE_MOCK="$(STRESS_USE_MOCK)" DRY_RUN="$(DRY_RUN)" ./scripts/stress/run.sh

stress-%:
	@SERVICE="$(SERVICE)" PROFILE="$(PROFILE)" URL="$(URL)" TOKEN="$(TOKEN)" RPS="$*" RATE="$(RATE)" DURATION="$(DURATION)" PRE_ALLOCATED_VUS="$(PRE_ALLOCATED_VUS)" MAX_VUS="$(MAX_VUS)" STRESS_USE_MOCK="$(STRESS_USE_MOCK)" DRY_RUN="$(DRY_RUN)" ./scripts/stress/run.sh

$(STRESS_NUMERIC_TARGETS):
	@:

# ============================================================================
# Тесты — детали в mk/test.mk
# ============================================================================

# Frontend тесты (создание компаний и инициализация агентов)
test-frontend:
	@echo "Запуск всех frontend тестов..."
	uv run pytest tests/frontend/api/ -v

# RAG тесты (с pgvector и SeaweedFS)
test-rag:
	@echo "Запуск RAG тестов (pgvector + SeaweedFS)..."
	docker-compose -f docker-compose-test.yaml up -d postgres-test redis-test seaweedfs-test
	uv run pytest tests/rag/ -v --tb=short

test-crawl-llm-live:
	@echo "Запуск crawl Linnex LLM live suite (CRAWL__E2E_LINNEX_LLM=1)..."
	CRAWL__E2E_LINNEX_LLM=1 uv run pytest -q \
		tests/search/integration/test_crawl_enrichment_e2e.py \
		tests/search/integration/test_crawl_enrichment_skip_e2e.py \
		tests/search/integration/test_crawl_multi_site_two_layer_strict_e2e.py::test_crawl_multi_site_two_layer_parse_search_then_llm_strict

test-crawl-strict-e2e:
	@echo "Strict crawl E2E: layer1 parse+search (real TaskIQ, no LLM)..."
	uv run pytest -q \
		tests/search/integration/test_crawl_multi_site_two_layer_strict_e2e.py::test_crawl_multi_site_layer1_parse_and_index_search_strict

# ============================================================================
# Канон / линты UI / i18n / логирование
# ============================================================================

check-ui-canon:
	@./scripts/gates/frontend/ui_canon.sh
	@uv run python -m scripts.gates.flows.flow_ui_canon

check-flow-ui-canon:
	@uv run python -m scripts.gates.flows.flow_ui_canon

# Field canon: запрет сырых <input>/<textarea>/<select> в apps/<svc>/ui/{pages,modals,components}/**
# кроме whitelist type= и data-canon (см. scripts/gates/frontend/field_canon.sh). Не входит в check-events-canon.
check-field-canon:
	@./scripts/gates/frontend/field_canon.sh

check-logging:
	@./scripts/gates/backend/logging_canon.sh

check-taskiq-canon:
	@uv run python -m scripts.gates.backend.taskiq

check-dependency-injection-canon:
	@uv run python -m scripts.gates.backend.dependency_injection

check-no-uvicorn:
	@./scripts/gates/backend/no_uvicorn.sh

check-a2a-fixtures:
	@uv run python -m scripts.generate.a2a_fixtures --check

check-a2a-fixtures-remote:
	@uv run python -m scripts.generate.a2a_fixtures --check-remote

check-ft-wheels:
	@./scripts/gates/repo/ft_wheels.sh

check-gpu-dockerfile-llm-model:
	@./scripts/gates/repo/gpu_dockerfile_llm_model.sh

check-ui-factories:
	@uv run python -m scripts.gates.frontend.ui_factories

check-command-rest-mirror:
	@uv run python -m scripts.gates.backend.command_rest_mirror

check-platform-events-canon:
	@uv run python -m scripts.gates.backend.platform_events

check-realtime-canon:
	@uv run python -m scripts.gates.backend.realtime

check-core-frontend-canon:
	@uv run python -m scripts.gates.frontend.core_frontend_canon
	@uv run python -m scripts.gates.frontend.embed_esm_closure

check-embed-esm:
	@uv run python -m scripts.gates.frontend.embed_esm_closure

check-voice-resolver:
	@uv run python -m scripts.gates.voice.resolver_usage

check-speakable-parity:
	@uv run python -m scripts.gates.voice.speakable_parity

check-tts-pipeline:
	@uv run python -m scripts.gates.voice.tts_pipeline_single_apply

check-company-ai:
	uv run python -m scripts.gates.ai.company_ai_canon

check-rag-post-retrieval-rerank:
	@uv run python -m scripts.gates.ai.rag_post_retrieval_rerank_single

check-file-reader-canon:
	@uv run python -m scripts.gates.files.file_reader

check-corpus-manifest:
	@uv run python -m scripts.gates.files.corpus_manifest

.PHONY: check-file-formats
check-file-formats:
	@uv run --offline --no-sync python -m scripts.gates.files.corpus_manifest --offline --report reports/files-acceptance/corpus-coverage.md

sync-example-docs:
	@uv run python -m scripts.generate.example_docs

check-voice-canon: check-voice-resolver check-speakable-parity check-tts-pipeline

check-files-canon:
	@uv run python -m scripts.gates.files.files_canon
	@uv run python -m scripts.gates.files.object_store
	@bash scripts/gates/files/files_ui_canon.sh

check-tool-tags:
	@uv run python -m scripts.gates.flows.tool_tags

check-mcp-branding-bundle:
	@uv run python -m scripts.gates.flows.mcp_branding_bundle

mcp-branding-seed:
	@uv run python -m scripts.tools.mcp_branding_seed

check-events-canon:
	uv run python -m scripts.gates --suite events

check-i18n:
	@./scripts/gates/frontend/i18n.sh

check-i18n-keys:
	@uv run python -m scripts.gates.frontend.i18n_keys --mode missing --strict

check-inline-docs:
	@uv run pytest tests/core/test_inline_docs_inventory.py -q

clean-i18n-unused:
	@uv run python -m scripts.tools.clean_i18n_unused --apply

build-i18n:
	uv run python -m scripts.build.i18n

# ============================================================================
# Базовый образ (используется при изменении core зависимостей в Dockerfile.base)
# ============================================================================

# Базовый образ собирается автоматически в CI (.github/workflows/build-base.yml)
# при изменении pyproject.toml / uv.lock / Dockerfile.base в master, либо вручную
# из Actions UI. Этот target — для локальной отладки Dockerfile.base (Docker Hub
# fallback). Production-источник — linnex.cr.cloud.ru/agent-lab-base:latest.
base:
	@echo "[local fallback] Сборка zambas/agent-lab-base:latest. Production: GHA workflow build-base.yml."
	docker buildx build --platform linux/amd64 -f Dockerfile.base -t zambas/agent-lab-base:latest --push .

# ============================================================================
# Kubernetes / Helm: деплой и операции
# ============================================================================

# Собрать deploy/helm/agent-lab/files/app-conf.json из корневого conf.json и overlay (канон + K8s-дельты).
render-helm-app-conf:
	uv run python deploy/scripts/render_helm_app_conf.py

require-image-tag:
	@if [ -z "$(strip $(IMAGE_TAG))" ]; then \
	  echo "IMAGE_TAG is required. Use immutable release tag, for example: make k8s-deploy IMAGE_TAG=<sha>"; \
	  exit 1; \
	fi
	@if [ "$(IMAGE_TAG)" = "latest" ]; then \
	  echo "IMAGE_TAG=latest is forbidden for production deploys: it breaks SERVER__DEPLOYMENT_VERSION and PWA static invalidation."; \
	  exit 1; \
	fi

# Локальная валидация чарта (без обращения к кластеру).
k8s-lint: render-helm-app-conf
	helm lint $(HELM_CHART) --set image.tag=lint

# Рендер чарта без apply (для проверки итоговых манифестов).
k8s-template: render-helm-app-conf require-image-tag
	helm template $(K8S_RELEASE) $(HELM_CHART) \
		--namespace $(K8S_NAMESPACE) \
		--values $(HELM_VALUES) \
		--values $(HELM_VALUES_PROD) \
		--set image.tag=$(IMAGE_TAG)

# Собрать отсутствующие образы коммита и выкатить их. Повторный запуск те же теги не собирает.
prod:
	bash deploy/scripts/prod.sh

.PHONY: agent-stores agent-stores-update agent-stores-verify
agent-stores:
	python3 deploy/scripts/agent_stores.py build

agent-stores-verify:
	python3 deploy/scripts/agent_stores.py verify

agent-stores-update:
	python3 deploy/scripts/agent_stores.py update

# Применить чарт в текущий kubeconfig-кластер. Атомарно, ждёт rollout.
# Секреты: jq + deploy/scripts/helm_platform_secrets_json.sh → helm --set-json (устойчиво к многострочным значениям).
# После helm — openfga_bootstrap_cluster.sh (Secret openfga-ids + pin store/model).
k8s-deploy: render-helm-app-conf require-image-tag
	@kubectl -n "$(K8S_NAMESPACE)" get pvc/sandbox-programs pvc/sandbox-environments -o name
	@bash -ec '\
	set -euo pipefail; \
	PREPULL_PULL_SECRET=linnex-cr-pull bash deploy/scripts/prepull-image.sh linnex.cr.cloud.ru/agent-lab:$(IMAGE_TAG); \
	OPENFGA_SET_ARGS=(); \
	eval "$$(PLATFORM_NS="$(K8S_NAMESPACE)" bash deploy/scripts/openfga_load_pinned_ids.sh)"; \
	PLATFORM_SECRETS="$$(HELM_NAMESPACE="$(K8S_NAMESPACE)" bash deploy/scripts/helm_platform_secrets_keep.sh)"; \
	HELM_WILL_CREATE_PLATFORM_SECRET=1 HELM_RELEASE="$(K8S_RELEASE)" HELM_NAMESPACE="$(K8S_NAMESPACE)" bash deploy/scripts/helm_precheck_install_secret_conflict.sh; \
	if [ -n "$${OPENFGA_STORE_ID:-}" ]; then OPENFGA_SET_ARGS+=(--set "openfga.storeId=$${OPENFGA_STORE_ID}"); fi; \
	if [ -n "$${OPENFGA_AUTHORIZATION_MODEL_ID:-}" ]; then OPENFGA_SET_ARGS+=(--set "openfga.authorizationModelId=$${OPENFGA_AUTHORIZATION_MODEL_ID}"); fi; \
	helm upgrade --install $(K8S_RELEASE) $(HELM_CHART) \
	  --namespace $(K8S_NAMESPACE) \
	  --create-namespace \
	  --values $(HELM_VALUES) \
	  --values $(HELM_VALUES_PROD) \
	  --set image.tag=$(IMAGE_TAG) \
	  --set litserve.image=$(LITSERVE_IMAGE) \
	  $${OPENFGA_SET_ARGS[@]+"$${OPENFGA_SET_ARGS[@]}"} \
	  --values - <<< "{\"platformSecrets\":$${PLATFORM_SECRETS}}" \
	  --wait --timeout $(HELM_WAIT_TIMEOUT); \
	PLATFORM_NS="$(K8S_NAMESPACE)" HELM_RELEASE="$(K8S_RELEASE)" HELM_CHART="$(HELM_CHART)" APPLY=1 \
	  bash deploy/scripts/openfga_bootstrap_cluster.sh \
	'
	@PLATFORM_NS=$(K8S_NAMESPACE) bash deploy/scripts/helm_cleanup_stale_ingress.sh

# Опционально: LAN-копия образов на вторую GPU-ноду (канон — одна нода, не нужно).
k8s-gpu-sync: require-image-tag
	IMAGE_APP=linnex.cr.cloud.ru/agent-lab:$(IMAGE_TAG) \
	IMAGE_GPU=linnex.cr.cloud.ru/agent-lab-gpu:$(IMAGE_TAG) \
	bash deploy/scripts/gpu_sync_release_images.sh

# Старые agent-lab{,-gpu} теги на master (оставляет in-use + 3 последних).
k8s-gpu-prune:
	bash deploy/scripts/gpu_prune_release_images.sh

# Bootstrap OpenFGA store+model (+ Secret openfga-ids). APPLY=0 — без helm pin.
k8s-openfga-bootstrap:
	@PLATFORM_NS=$(K8S_NAMESPACE) HELM_RELEASE=$(K8S_RELEASE) HELM_CHART=$(HELM_CHART) \
	  APPLY=$${APPLY:-1} bash deploy/scripts/openfga_bootstrap_cluster.sh

# SQL/KV → OpenFGA tuples в кластере (идемпотентно). SYNC_LOCAL_FLOWS_BACKFILL=1 — взять backfill.py с диска.
k8s-openfga-backfill:
	@PLATFORM_NS=$(K8S_NAMESPACE) \
	  SYNC_LOCAL_FLOWS_BACKFILL=$${SYNC_LOCAL_FLOWS_BACKFILL:-0} \
	  bash deploy/scripts/openfga_backfill_cluster.sh

# Снимок состояния кластера: ноды, поды, сервисы, ingress, PVC.
k8s-status:
	@echo "=== Nodes ==="
	@kubectl get nodes -o wide
	@echo ""
	@echo "=== Pods ($(K8S_NAMESPACE)) ==="
	@kubectl get pods -n $(K8S_NAMESPACE) -o wide
	@echo ""
	@echo "=== Services ($(K8S_NAMESPACE)) ==="
	@kubectl get svc -n $(K8S_NAMESPACE)
	@echo ""
	@echo "=== Ingress ($(K8S_NAMESPACE)) ==="
	@kubectl get ingress -n $(K8S_NAMESPACE)
	@echo ""
	@echo "=== PVC ($(K8S_NAMESPACE)) ==="
	@kubectl get pvc -n $(K8S_NAMESPACE)

# Поток логов конкретного Deployment: make k8s-logs SVC=frontend
k8s-logs:
	@if [ -z "$(SVC)" ]; then echo "Usage: make k8s-logs SVC=<deployment-name>"; exit 1; fi
	kubectl logs -n $(K8S_NAMESPACE) deployment/$(SVC) -f --tail=200

# Откат на предыдущую ревизию helm release.
k8s-rollback:
	helm rollback $(K8S_RELEASE) -n $(K8S_NAMESPACE)

# Снять блокировку Helm pending-* без rollback приложений (удалить только зависшие release Secret).
k8s-helm-clear-pending:
	HELM_NAMESPACE=$(K8S_NAMESPACE) HELM_RELEASE=$(K8S_RELEASE) bash deploy/scripts/helm_clear_pending_release.sh

# Adopt orphan-ресурсов в release / удаление legacy перед helm upgrade.
# Решает 'invalid ownership metadata; missing key app.kubernetes.io/managed-by'.
# Параметры: ORPHANS="ingress/foo ingress/bar"  LEGACY="ingress/old"
# Пример:
#   make k8s-helm-adopt-orphans \
#     ORPHANS="ingress/platform-services ingress/platform-frontend" \
#     LEGACY="ingress/platform"
k8s-helm-adopt-orphans:
	HELM_NAMESPACE=$(K8S_NAMESPACE) HELM_RELEASE=$(K8S_RELEASE) \
		bash deploy/scripts/helm_adopt_orphan_resources.sh \
		$(addprefix --delete-legacy=,$(LEGACY)) \
		$(ORPHANS)

# Полное удаление чарта (PVC сохраняются — их удалять вручную).
k8s-uninstall:
	helm uninstall $(K8S_RELEASE) -n $(K8S_NAMESPACE)

# Идемпотентный полный снос legacy docker compose стека на хосте (PROD-ready дисмисс).
# По умолчанию — dry-run (вывод inventory). Реальный снос: CONFIRM=1 make k8s-decommission-compose.
# Целевой хост: SSH_TARGET=root@<host>; default — master (см. _common.sh::MASTER_HOST_IP).
k8s-decommission-compose:
	@bash deploy/scripts/decommission-compose.sh

# Идемпотентный полный reset кластера: helm uninstall + namespace delete + snap remove microk8s --purge.
# По умолчанию — dry-run. Реальный reset: CONFIRM=1 make k8s-cluster-reset.
# После — bootstrap-master.sh + make k8s-deploy.
k8s-cluster-reset:
	@K8S_NAMESPACE=$(K8S_NAMESPACE) K8S_RELEASE=$(K8S_RELEASE) bash deploy/scripts/cluster-reset.sh

# Полная проверка здоровья кластера (deploy/scripts/cluster-health.sh).
# CHECK_PUBLIC=0 отключает curl-проверки публичных URL (например, в CI без доступа).
k8s-health:
	@CHECK_PUBLIC="$${CHECK_PUBLIC:-1}" PLATFORM_NS=$(K8S_NAMESPACE) bash deploy/scripts/cluster-health.sh

# Бэкап Postgres: $HOME/backups/platform/dump-<ts>.sql.gz. С S3=s3://... отправляет в Selectel.
k8s-backup:
	@PLATFORM_NS=$(K8S_NAMESPACE) bash deploy/scripts/backup-postgres.sh $(if $(S3),--s3 $(S3),)

# Пустые сервисные БД и Redis под 0001_initial. CONFIRM=1 обязателен. Перед этим — make k8s-backup.
k8s-reset-databases:
	@CONFIRM="$${CONFIRM:-0}" PLATFORM_NS=$(K8S_NAMESPACE) bash deploy/scripts/reset-service-databases.sh

# Восстановление: make k8s-restore FILE=$HOME/backups/platform/dump-...sql.gz [YES=1 — без подтверждения]
k8s-restore:
	@if [ -z "$(FILE)" ]; then echo "Usage: make k8s-restore FILE=<path/to/dump.sql.gz>"; exit 1; fi
	@PLATFORM_NS=$(K8S_NAMESPACE) YES="$${YES:-0}" bash deploy/scripts/restore-postgres.sh $(FILE)

# Обновить Secret platform-secrets через Helm (релиз уже установлен; те же переменные ENV, что для деплоя).
# Запуск: source .env.k8s.secrets && make k8s-secrets-sync
k8s-secrets-sync:
	@if [ -z "$(POSTGRES_PASSWORD)" ] || [ -z "$(AUTH_JWT_SECRET)" ]; then \
		echo "Заполните переменные окружения (POSTGRES_PASSWORD, AUTH_JWT_SECRET, ...). См. deploy/README.md"; \
		exit 1; \
	fi
	@if ! kubectl get ns "$(K8S_NAMESPACE)" >/dev/null 2>&1; then \
		echo "Namespace $(K8S_NAMESPACE) не найден. Сначала: make k8s-deploy (helm создаёт ns через --create-namespace)."; \
		exit 1; \
	fi
	@bash -ec '\
	set -euo pipefail; \
	helm upgrade $(K8S_RELEASE) $(HELM_CHART) \
	  --namespace $(K8S_NAMESPACE) \
	  --reuse-values \
	  --set-json "platformSecrets=$$(bash deploy/scripts/helm_platform_secrets_json.sh)" \
	  --wait --timeout $(HELM_WAIT_TIMEOUT) \
	'

# ============================================================================
# Помощь
# ============================================================================

help:
	@echo "============================================================================"
	@echo "Локальная разработка (Docker для БД/Redis, Python — на хосте):"
	@echo "============================================================================"
	@echo "  make mobile          - iOS и Android, проверка, сборка и внутренние выпуски"
	@echo "  make dev-up          - Инфра: Postgres :54321, Redis :63791, SeaweedFS, OpenFGA :9090 (+ bootstrap reports/openfga-dev.env + backfill tuples)"
	@echo "  make openfga-backfill - SQL roster/domain → OpenFGA tuples (после нового store / wipe)"
	@echo "  make dev-down        - Остановить dev"
	@echo "  make dev-logs        - Логи dev"
	@echo "  make dev-clean       - Полная очистка (включая volumes)"
	@echo "  make dev-seaweedfs-restart - Перезапуск SeaweedFS (фикс RequestTimeTooSkewed на macOS)"
	@echo ""
	@echo "  make app             - все Python-сервисы через mprocs (нужен make dev-up / openfga-dev.env)"
	@echo "  make app APP_KILL=1  - устаревший флаг: сироты стека зачищаются при каждом запуске"
	@echo ""
	@echo "============================================================================"
	@echo "Линтеры:"
	@echo "============================================================================"
	@echo "  make lint                  - Все линтеры (python + frontend)"
	@echo "  make lint-ts               - Только frontend (UI/i18n/logging)"
	@echo "  make lint FILE=<path>      - Точечно: .py → ruff+basedpyright, .js/.ts → lint-ts (tsc + UI-канон)"
	@echo "  make lint <path>           - То же: make lint apps/search/db/models.py"
	@echo ""
	@echo "============================================================================"
	@echo "Тесты:"
	@echo "============================================================================"
	@echo "  make test            - python lint + frontend-core + unit + retry"
	@echo "  make test-unit       - Только unit/API"
	@echo "  make test-rag        - RAG тесты"
	@echo "  make test-frontend   - Frontend API тесты"
	@echo "  make test-down       - Остановить test-стек"
	@echo ""
	@echo "============================================================================"
	@echo "Канон UI / i18n / логирование:"
	@echo "============================================================================"
	@echo "  make check-events-canon - core lib + apps + ui-factories + REST-зеркало + i18n"
	@echo "  make check-taskiq-canon - TaskSpec / enqueue / wire_worker канон"
	@echo "  make check-dependency-injection-canon - Pure DI application graph + legacy ratchet"
	@echo "  make check-embed-esm   - автономный embed: замыкание импортов без bare lit/@platform"
	@echo "  make check-i18n         - JSON ru/en парность"
	@echo "  make check-i18n-keys    - Cross-check код ↔ JSON"
	@echo "  make check-logging      - Канон structlog, get_logger, контракт"
	@echo ""
	@echo "============================================================================"
	@echo "UI (канон + core frontend + UI Kit L1):"
	@echo "============================================================================"
	@echo "  make ui                 - lint-ts + test-frontend-core (canon, unit, WTR browser + UI Kit)"
	@echo "  make ui-doc             - make ui + Playwright L2 doc scenarios + docs/scenarios/platform/ui-kit"
	@echo ""
	@echo "============================================================================"
	@echo "Миграции БД:"
	@echo "============================================================================"
	@echo "  make migrate                      - Накатить 0001_initial всех баз"
	@echo "  make migrate-new [s=flows]        - Снять диф моделей в 0001_initial.py"
	@echo ""
	@echo "============================================================================"
	@echo "Kubernetes / Helm деплой (см. deploy/README.md и deploy/cluster-setup.md):"
	@echo "============================================================================"
	@echo "  make render-helm-app-conf - conf.json + overlay -> files/app-conf.json"
	@echo "  make k8s-lint            - helm lint чарта"
	@echo "  make k8s-template        - Рендер всех манифестов в stdout (без apply)"
	@echo "  make prod                - выкатить коммит и обновить подключённые каталоги агентов"
	@echo "  make agent-stores        - проверить и собрать пакеты агентов без публикации"
	@echo "  make agent-stores-verify - сверить публичные OAuth, Git и MCP Registry без публикации"
	@echo "  make agent-stores-update - обновить версии изменившихся пакетов перед коммитом"
	@echo "  make k8s-deploy          - helm upgrade --install (--wait, timeout=$(HELM_WAIT_TIMEOUT))"
	@echo "  make k8s-deploy IMAGE_TAG=<sha> HELM_WAIT_TIMEOUT=45m - долгий первый install"
	@echo "  make k8s-status          - Снимок: nodes, pods, svc, ingress, pvc"
	@echo "  make k8s-logs SVC=frontend - Логи Deployment frontend"
	@echo "  make k8s-rollback        - helm rollback на предыдущую ревизию"
	@echo "  make k8s-helm-clear-pending - снять pending-upgrade/install/rollback у Helm (не откат Pod)"
	@echo "  make k8s-secrets-sync    - Обновить Secret platform-secrets через helm (--reuse-values)"
	@echo "  make k8s-uninstall       - helm uninstall (PVC сохраняются)"
	@echo "  make k8s-gpu-prune         - старые agent-lab теги на master (диск <85%)"
	@echo "  make k8s-openfga-bootstrap [APPLY=0] - Bootstrap OpenFGA (default APPLY=1: Secret openfga-ids + helm pin)"
	@echo "  make k8s-openfga-backfill - SQL/KV roster → OpenFGA tuples в поде (после wipe store / смены ключей)"
	@echo "  make k8s-health          - Полная проверка кластера (deploy/scripts/cluster-health.sh)"
	@echo "  make k8s-backup [S3=s3://...] - pg_dumpall в $HOME/backups/platform/ (опционально в Selectel S3)"
	@echo "  make k8s-restore FILE=<path>  - Восстановление дампа в pod postgres-0"
	@echo ""
	@echo "============================================================================"
	@echo "Документация (Zensical):"
	@echo "============================================================================"
	@echo "  make doc        - docs_prepare + zensical RU/EN build → documentation-dist/"
	@echo "  make doc-serve  - docs_prepare + zensical serve (локальный предпросмотр)"
	@echo "  make doc-clean  - Удалить собранную документацию"
	@echo "  make test-ui-doc - test-ui затем make doc"

include mk/lint.mk
include mk/app.mk
include mk/test.mk
include mk/migrate.mk
include mk/mobile.mk

# Документация
.PHONY: doc doc-serve doc-serve-zensical doc-docker doc-clean docs-build docs-serve docs-clean docs-docker-build

doc: ui-build
	@echo "Локальная сборка документации (Zensical RU + EN)..."
	rm -rf documentation-dist build/documentation-ru build/documentation-en build/zensical-en-out
	uv run python -m scripts.docs.extract_openapi
	uv run python -m scripts.docs.ui_kit_docs
	uv run python -m scripts.gates.repo.scenario_docs_quality --warnings-ok
	uv run python -m scripts.docs.prepare
	uv run python -m scripts.gates.repo.docs_locale_parity
	uv run --group docs zensical build --clean --config-file build-zensical.ru.toml
	uv run --group docs zensical build --clean --config-file build-zensical.en.toml
	mkdir -p documentation-dist/en
	cp -a build/zensical-en-out/. documentation-dist/en/
	uv run python -m scripts.docs.postprocess
	uv run python -m scripts.docs.seo_postbuild
	uv run python -m scripts.gates.repo.docs_locale_parity --site documentation-dist
	@echo "Документация: documentation-dist/ и documentation-dist/en/ (монтирование /documentation/)"

doc-serve:
	@echo "Предпросмотр документации в топологии платформы: /documentation + /static/core + proxy API"
	@echo "Нужны: make doc (артефакт documentation-dist/) и make app (frontend + flows)."
	@echo "Откройте http://127.0.0.1:8000/documentation/"
	@test -d documentation-dist || (echo "Сначала выполните: make doc" && exit 1)
	uv run python -m scripts.docs.dev_server --host 127.0.0.1 --port 8000

doc-serve-zensical:
	@echo "Только вёрстка Zensical (без /static/core — Ask AI не работает)."
	uv run python -m scripts.docs.ui_kit_docs
	uv run python -m scripts.docs.prepare
	uv run --group docs zensical serve --config-file zensical.ru.toml

doc-ui-kit:
	uv run python -m scripts.docs.ui_kit_docs

doc-docker:
	docker build --target docs-builder -t agent-lab-docs .
	@echo "Образ agent-lab-docs; статика в контейнере: /app/documentation-dist/"

doc-clean:
	@echo "Очистка артефактов документации..."
	rm -rf documentation-dist/ build/documentation-ru build/documentation-en build/zensical-en-out site/ .cache

# Алиасы для обратной совместимости
docs-build: doc
docs-serve: doc-serve
docs-docker-build: doc-docker
docs-clean: doc-clean

# --- Linnex Agent (Cargo workspace desktop/) ---
# Сайдкар IDE-агента и бандл окна нужны уже на компиляции src-tauri (externalBin и frontendDist).

.PHONY: desktop-prepare desktop-lint desktop-test desktop-dev desktop-build desktop-verify

desktop-prepare:
	uv run python -m scripts.build.desktop_sidecar
	npm run build:desktop-ui

desktop-lint: desktop-prepare
	cd desktop && cargo fmt --all --check
	cd desktop && cargo clippy --workspace --all-targets --locked -- -D warnings

desktop-test: desktop-prepare
	cd desktop && cargo test --workspace --locked

desktop-dev: desktop-prepare
	cd desktop/src-tauri && npx tauri dev

desktop-build:
	uv run python -m scripts.build.desktop_sidecar --release
	npm run build:desktop-ui
	cd desktop/src-tauri && npx tauri build

# Отдельно от воспроизводимых сценариев с очередью ответов. Отправляются только синтетические данные.
.PHONY: desktop-live-verify
desktop-live-verify:
	@case "$$LINNEX_DESKTOP_LIVE_PROVIDERS" in *[a-zA-Z]*) ;; *) echo "Укажите LINNEX_DESKTOP_LIVE_PROVIDERS, например groq,google" >&2; exit 2 ;; esac
	uv run python -m scripts.testing.stack status
	uv run pytest tests/flows/integration/test_desktop_agent_live.py -q --junitxml=reports/desktop/live.xml

# Зависит от доступности трёх внешних лент и страницы тарифа, отдельный результат приёмки.
.PHONY: desktop-sources-verify
desktop-sources-verify:
	uv run python -m scripts.testing.stack status
	uv run pytest tests/ui/e2e/test_flows_market_digest.py tests/ui/e2e/test_flows_price_watch.py::test_price_watch_public -n1 -q --junitxml=reports/desktop/sources.xml

.PHONY: desktop-ui-verify
desktop-ui-verify:
	npm run typecheck:ui
	npm run test:core-unit:fast -- tests/frontend_core/unit/flow-ui tests/frontend_core/unit/flows/editor-client-tools.spec.ts
	npm run test:core-browser -- --files 'tests/frontend_core/browser/companion/*.spec.ts' 'tests/frontend_core/browser/flow-ui/*.spec.ts' 'tests/frontend_core/browser/flows/chat*.spec.ts'

# Единая точка сдачи окна: живой стек (make test-up заранее) → e2e-бинарник → suite → coverage gate.
desktop-verify: desktop-ui-verify
	uv run python -m scripts.testing.stack status
	cd desktop && cargo build -p linnex-agent-app --features e2e
	uv run pytest \
		tests/flows/api/test_company_assistant.py \
		tests/flows/integration/test_agent_memory_experience.py \
		tests/flows/integration/test_chat_workspace.py \
		tests/flows/integration/test_client_tool_dispatch.py \
		tests/flows/integration/test_client_tools_mixed_wave.py \
		tests/flows/integration/test_lara_documents_skills_runtime.py \
		tests/flows/integration/test_lara_memory_end_to_end.py \
		tests/flows/integration/test_lara_memory_isolation.py \
		tests/flows/integration/test_lara_worktracker_skills_runtime.py \
		tests/flows/integration/test_memory_capture_scopes.py \
		tests/scripts/test_desktop_coverage.py \
		tests/flows/core/test_effective_llm_config_company.py \
		tests/sandbox/test_kata_publication.py::test_sdk_program \
		-q --junitxml=reports/desktop/backend.xml
	uv run pytest tests/ui/e2e/test_embed_autoload_browser.py tests/ui/e2e/test_embed_memory_brain.py \
		tests/ui/e2e/test_landing_demo_chat_drawer.py -q --junitxml=reports/desktop/embed.xml
	uv run pytest tests/ui/e2e/test_flows_director_workspace.py tests/ui/e2e/test_flows_invoice_reconciliation.py tests/ui/e2e/test_flows_briefing_deck.py tests/ui/e2e/test_flows_meeting_actions.py tests/ui/e2e/test_flows_tender_response.py tests/ui/e2e/test_flows_policy_reader.py tests/ui/e2e/test_flows_purchase_review.py tests/ui/e2e/test_flows_price_watch.py::test_price_watch tests/ui/e2e/test_flows_deal_brief.py tests/ui/e2e/test_flows_reconciliation_benchmark.py tests/ui/e2e/test_flows_return_support.py tests/ui/e2e/test_flows_node_fields.py tests/ui/e2e/test_flows_source_regression.py tests/core/files/test_word_paragraphs.py tests/flows/core/state/test_file_replay.py tests/files/test_concurrent_replace.py tests/office/test_onlyoffice_sessions.py -q -n1 --dist=loadfile --junitxml=reports/desktop/flows.xml
	uv run pytest tests/ui/desktop/ -q --junitxml=reports/desktop/results.xml -o junit_suite_name=desktop-$$(git rev-parse HEAD)
	uv run python -m scripts.gates.desktop.coverage_matrix --junit reports/desktop/results.xml --sha $$(git rev-parse HEAD)
