#!/usr/bin/env bash
# Выкатка продакшена с любой машины, где есть репозиторий, Docker и kubectl.
# Образ коммита уже в linnex.cr.cloud.ru — только pre-pull и Helm.
# Тега нет — сборка linux/amd64 этого коммита и push, затем выкатка.

# shellcheck source=deploy/scripts/_common.sh
source "$(dirname "$0")/_common.sh"
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

if [[ $# -gt 1 || ($# -eq 1 && $1 != --publish-images && $1 != --publish-bases) ]]; then
  log_error "Usage: prod.sh [--publish-images|--publish-bases]"
  exit 2
fi

require_command git || exit 1
require_command docker || exit 1
require_command python3 || exit 1
if [[ $# -eq 0 ]]; then
  python3 -m deploy.scripts.gitverse_deploy check
  make render-helm-app-conf
  require_command helm || exit 1
  require_command kubectl || exit 1
fi

if [ -z "${CLOUD_RU_KEY_ID:-}" ] || [ -z "${CLOUD_RU_KEY_SECRET:-}" ]; then
  if ! command -v security >/dev/null 2>&1; then
    log_error "нужны CLOUD_RU_KEY_ID и CLOUD_RU_KEY_SECRET"
    exit 1
  fi
  CLOUD_RU_KEY_ID="$(security find-generic-password -s cloudru-linnex -a key-id -w)"
  CLOUD_RU_KEY_SECRET="$(security find-generic-password -s cloudru-linnex -a key-secret -w)"
  export CLOUD_RU_KEY_ID CLOUD_RU_KEY_SECRET
fi
if [ -z "${CLOUD_RU_KEY_ID}" ] || [ -z "${CLOUD_RU_KEY_SECRET}" ]; then
  log_error "пустой ключ linnex.cr.cloud.ru"
  exit 1
fi

SHA="$(git rev-parse HEAD)"
TAG="${SHA:0:7}"
if [ "${#TAG}" -ne 7 ]; then
  log_error "короткий SHA не собрался из ${SHA}"
  exit 1
fi
PG_REV="$(git rev-parse "HEAD:deploy/postgres" | cut -c1-12)"
if [ "${#PG_REV}" -ne 12 ]; then
  log_error "ревизия deploy/postgres не собралась"
  exit 1
fi

REGISTRY="linnex.cr.cloud.ru"
APP_IMAGE="${REGISTRY}/agent-lab:${TAG}"
GPU_IMAGE="${REGISTRY}/agent-lab-gpu:${TAG}"
ROUTER_IMAGE="${REGISTRY}/agent-lab-router:${TAG}"
PG_IMAGE="${REGISTRY}/agent-lab-postgres:latest"

log_section "prod ${TAG}"
if [ -n "$(git status --porcelain)" ]; then
  log_info "в образ входит коммит ${SHA}, незакоммиченные файлы не входят"
fi

have_manifest() {
  local repo="$1"
  local tag="$2"
  local code
  set +e
  bash deploy/scripts/cloudru_manifest_digest.sh "$repo" "$tag" >/dev/null
  code=$?
  set -e
  if [ "$code" -eq 0 ]; then
    return 0
  fi
  if [ "$code" -eq 44 ]; then
    return 1
  fi
  exit "$code"
}

# Match the input paths in the two base-image workflows. A later unrelated
# commit must not pick up an older dependency set from a mutable registry tag.
base_digest_for_release() {
  local repo="$1" dockerfile="$2" workflow="$3" revision tag code
  revision="$(git log -1 --first-parent --format=%H "$SHA" -- \
    .python-version sdk/pyproject.toml pyproject.toml uv.lock \
    core/Cargo.toml core/Cargo.lock core/authz/native core/billing/native core/capabilities/native core/http/native core/http/transport core/native/python \
    "$dockerfile" ".github/workflows/$workflow")" || return 1
  if [[ -z "$revision" ]]; then
    log_error "не найдена ревизия зависимостей $repo" >&2
    return 1
  fi
  # Manual workflow_dispatch may have built the same inputs at HEAD.
  for tag in "$revision" "$SHA"; do
    if bash deploy/scripts/cloudru_manifest_digest.sh "$repo" "$tag"; then
      return 0
    else
      code=$?
    fi
    [[ "$code" -eq 44 ]] || return "$code"
    [[ "$tag" != "$SHA" ]] || break
  done
  if [[ "$MODE" == --publish-bases ]]; then
    log_do "сборка ${REGISTRY}/${repo}:${revision}" >&2
    git archive --format=tar "$revision" | "${BUILD_IMAGE[@]}" --file "$dockerfile" \
      --tag "${REGISTRY}/${repo}:${revision}" - >&2 || return $?
    bash deploy/scripts/cloudru_manifest_digest.sh "$repo" "$revision"
    return $?
  fi
  log_error "нет базы ${REGISTRY}/${repo}:${revision}. Запустите make base для ${SHA}" >&2
  return 44
}

TREE=""
TREE_ARCHIVE=""
cleanup() {
  if [ -n "${TREE_ARCHIVE}" ]; then
    rm -f "${TREE_ARCHIVE}"
  fi
  if [ -n "${TREE}" ]; then
    rm -rf "${TREE}"
  fi
}
trap cleanup EXIT

ensure_tree() {
  if [ -n "${TREE}" ]; then
    return 0
  fi
  TREE="$(mktemp -d)"
  TREE_ARCHIVE="${TREE}.tar"
  log_do "дерево коммита ${TAG}"
  git archive --format=tar --output="${TREE_ARCHIVE}" "${SHA}"
  tar -x -f "${TREE_ARCHIVE}" -C "${TREE}"
  python3 "${TREE}/scripts/docs/source_dates.py" "${SHA}" > "${TREE}/scripts/docs/source_dates.json"
  rm -f "${TREE_ARCHIVE}"
  TREE_ARCHIVE=""
  if [ ! -f "${TREE}/Dockerfile" ]; then
    log_error "в архиве ${SHA} нет Dockerfile"
    exit 1
  fi
}

if [[ $# -eq 0 ]]; then
  ensure_tree
  # A rollback to a commit predating agent packages has no store release.
  if [[ -f "$TREE/deploy/scripts/agent_stores.py" ]]; then
    python3 "$TREE/deploy/scripts/agent_stores.py" check
  else
    log_skip "в коммите ${TAG} нет пакетов агентов"
  fi
fi

bash deploy/scripts/cloudru_docker_config.sh

BUILD_IMAGE=(docker buildx build --platform linux/amd64 --pull --push)
if [ "$(docker info --format '{{.HTTPProxy}}' 2>/dev/null || true)" = "http.docker.internal:3128" ]; then
  BUILD_IMAGE+=(
    --build-arg "HTTP_PROXY=http://http.docker.internal:3128"
    --build-arg "HTTPS_PROXY=http://http.docker.internal:3128"
    --build-arg "NO_PROXY=pypi-mirror.gitverse.ru,npm-mirror.gitverse.ru"
  )
fi

MODE="${1:-}"
if [[ "$MODE" == --publish-bases ]]; then
  base_digest_for_release agent-lab-base Dockerfile.base build-base.yml
  base_digest_for_release agent-lab-base-gpu Dockerfile.base.gpu build-base-gpu.yml
  log_ok "базы CPU и GPU для ${SHA} проверены в ${REGISTRY}"
  exit 0
fi

if have_manifest agent-lab "${TAG}"; then
  log_skip "образ ${APP_IMAGE}"
else
  ensure_tree
  base_digest="$(base_digest_for_release agent-lab-base Dockerfile.base build-base.yml)"
  log_do "сборка ${APP_IMAGE}"
  "${BUILD_IMAGE[@]}" \
    --target full \
    --build-arg "BASE_IMAGE=${REGISTRY}/agent-lab-base@${base_digest}" \
    -t "${APP_IMAGE}" \
    "${TREE}"
fi

if have_manifest agent-lab-router "${TAG}"; then
  log_skip "образ ${ROUTER_IMAGE}"
else
  ensure_tree
  log_do "сборка ${ROUTER_IMAGE}"
  "${BUILD_IMAGE[@]}" --file "${TREE}/Dockerfile.router" \
    -t "${ROUTER_IMAGE}" "${TREE}"
fi

if have_manifest agent-lab-gpu "${TAG}"; then
  log_skip "образ ${GPU_IMAGE}"
else
  ensure_tree
  gpu_digest="$(base_digest_for_release agent-lab-base-gpu Dockerfile.base.gpu build-base-gpu.yml)"
  log_do "сборка ${GPU_IMAGE}"
  "${BUILD_IMAGE[@]}" \
    --file "${TREE}/Dockerfile.gpu" \
    --build-arg "BASE_GPU_IMAGE=${REGISTRY}/agent-lab-base-gpu@${gpu_digest}" \
    -t "${GPU_IMAGE}" \
    "${TREE}"
fi

if [[ ${1:-} == --publish-images ]]; then
  log_ok "образы приложения, Router и GPU ${TAG} опубликованы"
  exit 0
fi

if have_manifest agent-lab-postgres "${PG_REV}"; then
  log_skip "образ postgres ${PG_REV}"
else
  ensure_tree
  log_do "сборка ${PG_IMAGE}"
  "${BUILD_IMAGE[@]}" \
    --file "${TREE}/deploy/postgres/Dockerfile" \
    -t "${PG_IMAGE}" \
    -t "${REGISTRY}/agent-lab-postgres:${PG_REV}" \
    "${TREE}"
  PREPULL_PULL_SECRET=linnex-cr-pull PREPULL_PULL_POLICY=Always PREPULL_TIMEOUT_SEC=1500 \
    bash deploy/scripts/prepull-image.sh "${PG_IMAGE}"
fi

for image in "$ROUTER_IMAGE" "$GPU_IMAGE"; do
  log_do "pre-pull $image"
  PREPULL_PULL_SECRET=linnex-cr-pull bash deploy/scripts/prepull-image.sh "$image"
done

log_do "helm ${TAG}"
python3 -m deploy.scripts.gitverse_deploy deploy "$SHA"

log_do "проверка кластера"
bash deploy/scripts/cluster-health.sh
if [[ -f "$TREE/deploy/scripts/agent_stores.py" ]]; then
  log_do "каталоги агентов для ${TAG}"
  python3 "$TREE/deploy/scripts/agent_stores.py" release --output "$ROOT/.cache/agent-stores" || {
    log_error "прод ${TAG} развёрнут, ошибка выпуска интеграций агентов"
    exit 1
  }
fi
log_ok "prod ${TAG}"
