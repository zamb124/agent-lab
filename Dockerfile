# Python 3.14t (free-threaded, PEP 779) + Granian. Единая версия для всех окружений
# (dev/test/prod). Всё тяжёлое (apt-runtime, Node/Go/.NET, /opt/venv с torch + ML
# deps + FastAPI + Granian) предсобрано в `linnex.cr.cloud.ru/agent-lab-base:latest`
# через workflow `.github/workflows/build-base.yml`. Сам main Dockerfile делает
# COPY кода и доставляет пакеты с зеркал GitVerse и Яндекса.
#
# Когда пересобирается base: автоматически в CI при изменении pyproject.toml /
# uv.lock / Dockerfile.base в main, либо вручную через Actions UI.

# ============================================
# Этап 1: базовый образ (предсобранный, содержит весь Python-стек)
# ============================================
ARG BASE_IMAGE=linnex.cr.cloud.ru/agent-lab-base:latest
ARG PIP_INDEX_URL=https://pypi.org/simple
ARG NPM_REGISTRY=https://registry.npmjs.org
FROM rust:1.100.1-bookworm AS sandbox-builder
WORKDIR /source
COPY apps/sandbox/ ./apps/sandbox/
COPY core/capabilities/sandbox_libraries.json ./core/capabilities/
COPY core/billing/sandbox_included_ms ./core/billing/
RUN --mount=type=cache,target=/usr/local/cargo/registry     cargo build --manifest-path apps/sandbox/Cargo.toml --release --locked --package sandbox

FROM ${BASE_IMAGE} AS base-final
COPY --from=sandbox-builder /source/apps/sandbox/target/release/sandbox /usr/local/bin/sandbox
ARG PIP_INDEX_URL
ARG NPM_REGISTRY

ENV PYTHONUNBUFFERED=1
ENV PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

# GeoIP DB-IP Lite (CC-BY) лежит в репозитории: сборка не ходит на download.db-ip.com.
RUN mkdir -p /app/data/geoip
COPY core/geoip/dbip-country-lite-2026-11.csv.gz /app/data/geoip/dbip-country.csv.gz
COPY core/geoip/NOTICE.md /app/data/geoip/NOTICE.md
COPY apps/sandbox/sdk/requirements.txt ./apps/sandbox/sdk/requirements.txt
COPY apps/sandbox/sdk/package*.json ./apps/sandbox/sdk/

# Reject a stale base before assembling the release image.
RUN python -B -c 'import sys; from livekit import rtc; assert not sys._is_gil_enabled()'

# Предсобранные библиотеки sandbox: под с readOnlyRootFilesystem не качает колёса на старте.
# Каталоги читает uid 10001 (securityContext пода sandbox).
RUN --mount=type=cache,id=linnex-sandbox-uv,target=/var/cache/sdk-python,sharing=locked \
    --mount=type=cache,id=linnex-sandbox-npm,target=/var/cache/sdk-node,sharing=locked \
    groupadd --system --gid 10001 sandbox \
    && useradd --system --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin sandbox \
    && mkdir -p /opt/sandbox/sandbox-python-site /opt/sandbox/sandbox-node-modules \
    && UV_HTTP_TIMEOUT=300 uv pip install --cache-dir /var/cache/sdk-python --link-mode copy \
        --python /opt/venv/bin/python --index-url "${PIP_INDEX_URL}" --target /opt/sandbox/sandbox-python-site \
        -r apps/sandbox/sdk/requirements.txt \
    && cp apps/sandbox/sdk/package*.json /opt/sandbox/sandbox-node-modules/ \
    && npm ci --cache /var/cache/sdk-node --prefer-offline --ignore-scripts --prefix /opt/sandbox/sandbox-node-modules \
        --omit=dev --no-audit --no-fund --registry "${NPM_REGISTRY}" --replace-registry-host=npmjs \
    && python -c "import hashlib, pathlib; src=pathlib.Path('apps/sandbox/sdk/requirements.txt').read_bytes(); pathlib.Path('/opt/sandbox/sandbox-python-site/.requirements.sha256').write_text(hashlib.sha256(src).hexdigest())" \
    && python -c "import hashlib, pathlib; src=pathlib.Path('apps/sandbox/sdk/package.json').read_bytes()+pathlib.Path('apps/sandbox/sdk/package-lock.json').read_bytes(); pathlib.Path('/opt/sandbox/sandbox-node-modules/.package.sha256').write_text(hashlib.sha256(src).hexdigest())" \
    && chmod -R a+rX /opt/sandbox

# Обновления приложения не должны пересобирать gopls и повторно скачивать LSP.
COPY apps/sandbox/lsp/package*.json /opt/sandbox/sandbox-node-lsp-modules/
RUN --mount=type=cache,target=/root/go/pkg/mod \
    --mount=type=cache,target=/root/.cache/go-build \
    --mount=type=cache,target=/root/.nuget/packages \
    --mount=type=cache,id=linnex-sandbox-npm,target=/var/cache/sdk-node,sharing=locked \
    n=0; until ( \
      npm ci --cache /var/cache/sdk-node --prefer-offline --ignore-scripts --omit=dev \
        --prefix /opt/sandbox/sandbox-node-lsp-modules --no-audit --no-fund \
        --registry "${NPM_REGISTRY}" --replace-registry-host=npmjs \
      && rm -rf /opt/sandbox/sandbox-csharp-lsp \
      && GOBIN=/opt/sandbox/sandbox-go-lsp/bin go install golang.org/x/tools/gopls@v0.24.0 \
      && dotnet tool install csharp-ls --version 0.28.0 --tool-path /opt/sandbox/sandbox-csharp-lsp \
      && chmod -R a+rX /opt/sandbox/sandbox-*-lsp* \
    ); do \
      n=$((n + 1)); \
      if [ "$n" -ge 5 ]; then exit 1; fi; \
      sleep $((n * 15)); \
    done
COPY core/ ./core/
COPY mobile/config/products.json ./mobile/config/products.json
RUN --mount=type=cache,target=/root/.cache/uv \
    python -c 'from pathlib import Path; from core.capabilities.lsp_commands import python_lsp_interpreter; python_lsp_interpreter(Path("/opt/sandbox"))' \
    && chmod -R a+rX /opt/sandbox/sandbox-python-lsp-venv
COPY apps/ ./apps/
COPY scripts/ ./scripts/
COPY migrations/ ./migrations/
COPY conf/ ./conf/
COPY tests/ui/design-system/catalog.yaml ./tests/ui/design-system/catalog.yaml
COPY tests/ui/design-system/components ./tests/ui/design-system/components

# UI-бандлы: tsc (strict) и esbuild per-app → apps/<svc>/ui-dist/. В образ уходит
# только скомпилированный вывод — браузер грузит index.js + hashed chunks,
# mount отдаёт ui-dist (core/app/spa.py).
FROM linnex.cr.cloud.ru/library/node:26-bookworm-slim AS ui-builder
ARG NPM_REGISTRY
WORKDIR /app
COPY package.json package-lock.json ./
RUN --mount=type=cache,id=linnex-ui-npm,target=/root/.npm,sharing=locked \
    --mount=type=bind,source=scripts/build/install-ui-deps.sh,target=/tmp/install-ui-deps.sh \
    sh /tmp/install-ui-deps.sh
COPY tsconfig.json tsconfig.base.json ./
COPY scripts/build/*.ts ./scripts/build/
COPY mobile/config/products.json ./mobile/config/products.json
COPY core/frontend/static ./core/frontend/static
COPY core/i18n/translations ./core/i18n/translations
COPY core/billing/memory_allowance.json ./core/billing/
COPY core/identity/mcp_clients.json ./core/identity/
COPY core/ai/router_quickstart.json ./core/ai/
COPY tests/ ./tests/
COPY apps/ ./apps/
RUN npm run typecheck:ui \
    && npm run build:ui \
    && for d in apps/*/ui-dist; do mkdir -p "/out/$d" && cp -a "$d/." "/out/$d/"; done \
    && mkdir -p /out/core/frontend && cp -a core/frontend/embed-dist /out/core/frontend/embed-dist

# ============================================
# Сборщик документации (статический сайт Zensical), после ui-builder —
# esbuild для docs/javascripts приезжает из его node_modules.
# ============================================
# Сборка документации использует базовый интерпретатор и зависимости платформы.
FROM ${BASE_IMAGE} AS docs-builder
ARG PIP_INDEX_URL
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY sdk/ ./sdk/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv export --frozen --only-group docs --no-annotate --no-header -o /tmp/docs.txt && \
    uv pip install --python "${VIRTUAL_ENV}/bin/python" \
        --index-url "${PIP_INDEX_URL}" -r /tmp/docs.txt && \
    uv pip check --python "${VIRTUAL_ENV}/bin/python"
ENV PYTHONPATH=/app
# esbuild — статические Go-бинари из ui-builder стейджа (без node-рантайма)
COPY --from=ui-builder /app/node_modules/@esbuild ./node_modules/@esbuild
COPY zensical.ru.toml zensical.en.toml ./
# conf.json — канонический домен/имя бренда для SEO-скриптов (seo_config.py)
COPY conf.json ./
COPY docs ./docs
COPY core/__init__.py ./core/__init__.py
COPY core/types.py ./core/types.py
COPY --from=ui-builder /app/core/ai/router_quickstart.json ./core/ai/
COPY core/utils/__init__.py ./core/utils/__init__.py
COPY core/utils/slug.py ./core/utils/slug.py
COPY core/utils/time.py ./core/utils/time.py
COPY core/i18n/translations/ru/landing.json ./core/i18n/translations/ru/landing.json
COPY core/i18n/translations/ru/frontend_products.json ./core/i18n/translations/ru/frontend_products.json
COPY core/i18n/translations/en/landing.json ./core/i18n/translations/en/landing.json
COPY core/i18n/translations/en/frontend_products.json ./core/i18n/translations/en/frontend_products.json
COPY core/frontend/static/assets/service_logos ./core/frontend/static/assets/service_logos
COPY scripts/__init__.py ./scripts/__init__.py
COPY scripts/docs ./scripts/docs
COPY scripts/seo ./scripts/seo
COPY blog ./blog
COPY apps/frontend/ui/assets/images/blog ./apps/frontend/ui/assets/images/blog
RUN python -m scripts.docs.prepare && \
    zensical build --clean --config-file build-zensical.ru.toml && \
    zensical build --clean --config-file build-zensical.en.toml && \
    python -m scripts.seo.blog_build && \
    mkdir -p documentation-dist/en && \
    cp -a build/zensical-en-out/. documentation-dist/en/ && \
    python -m scripts.docs.postprocess && \
    python -m scripts.docs.seo_postbuild

# Full — production target для CI/CD (build-push-action target=full).
# Один immutable образ для всех 15 application Deployment'ов + 5 TaskIQ workers
# + db-migrate init container. Конкретная команда задаётся через `command:`
# в values.yaml (granian-CLI с per-service флагами и static-path-mount).
# Включает docs-builder артефакт и собранные UI-бандлы (npm lazy-чанки —
# внутри apps/<svc>/ui-dist/chunks/).
FROM base-final AS full
# Проверяем именно исходники образа, даже если релиз собирают без локального make lint.
# Тесты и исходные скриншоты нужны только этой команде.
RUN --mount=type=bind,source=tests/ui,target=/app/tests/ui \
    --mount=type=bind,source=docs,target=/app/docs \
    --mount=type=bind,source=conf.json,target=/app/conf.json \
    python -m scripts.gates.repo.scenario_docs_quality --warnings-ok && \
    python -m scripts.gates.repo.public_seo
COPY --from=docs-builder /app/documentation-dist ./documentation-dist
COPY --from=docs-builder /app/seo-dist ./seo-dist
COPY --from=ui-builder /out/apps/ ./apps/
COPY --from=ui-builder /out/core/frontend/embed-dist ./core/frontend/embed-dist
EXPOSE 8001 8002 8003 8004 8005 8006 8008 8009 8010 8015 8029
