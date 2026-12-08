#!/usr/bin/env bash
# Копирует в linnex.cr.cloud.ru внешние базовые образы Node, Python, pgvector и uv.
# Источник — dh-mirror.gitverse.ru; платформенные base images собираются прямо в Cloud.ru.
# Повторный запуск для уже лежащего тега — no-op. Нет тега в источнике — падение.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=_common.sh
source "$SCRIPT_DIR/_common.sh"

if [ -x "${SCRIPT_DIR}/../bin/linux-amd64/skopeo" ] && [ "$(uname -s)-$(uname -m)" = "Linux-x86_64" ]; then
  export PATH="${SCRIPT_DIR}/../bin/linux-amd64:${PATH}"
fi
require_command skopeo || exit 1
require_command python3 || exit 1
require_command curl || exit 1

DEST_REGISTRY="${CLOUD_RU_REGISTRY:-linnex.cr.cloud.ru}"
KEYCHAIN_SERVICE="cloudru-linnex"

if [ -z "${CLOUD_RU_KEY_ID:-}" ] || [ -z "${CLOUD_RU_KEY_SECRET:-}" ]; then
  require_command security || exit 1
  if ! CLOUD_RU_KEY_ID="$(security find-generic-password -s "${KEYCHAIN_SERVICE}" -a key-id -w)"; then
    log_error "в связке ключей нет ${KEYCHAIN_SERVICE} key-id"
    exit 1
  fi
  if ! CLOUD_RU_KEY_SECRET="$(security find-generic-password -s "${KEYCHAIN_SERVICE}" -a key-secret -w)"; then
    log_error "в связке ключей нет ${KEYCHAIN_SERVICE} key-secret"
    exit 1
  fi
fi
umask 077
WORK="$(mktemp -d)"
trap 'rm -rf "${WORK}"; unset CLOUD_RU_KEY_ID CLOUD_RU_KEY_SECRET' EXIT

export DEST_REGISTRY CLOUD_RU_KEY_ID CLOUD_RU_KEY_SECRET

printf '%s\n' '{"default":[{"type":"insecureAcceptAnything"}]}' > "${WORK}/policy.json"

python3 - "${WORK}/auth.json" <<'PY'
import base64
import json
import os
import sys
from pathlib import Path

def auth(user: str, secret: str) -> str:
    return base64.b64encode(f"{user}:{secret}".encode()).decode()

payload = {
    "auths": {
        os.environ["DEST_REGISTRY"]: {
            "auth": auth(os.environ["CLOUD_RU_KEY_ID"], os.environ["CLOUD_RU_KEY_SECRET"])
        },
    }
}
Path(sys.argv[1]).write_text(json.dumps(payload))
Path(sys.argv[1]).chmod(0o600)
PY

# Проверка, что ключ принимается реестром как Key ID и Key Secret, до копирования гигабайтов.
token_code="$(curl --http1.1 -sS -o "${WORK}/token.json" -w '%{http_code}' \
  -u "${CLOUD_RU_KEY_ID}:${CLOUD_RU_KEY_SECRET}" \
  "https://id.cloud.ru/auth/system/docker/token?service=&scope=ar.product.info")"
if [ "${token_code}" != "200" ]; then
  log_error "Cloud.ru не принял ключ как Key ID и Key Secret (HTTP ${token_code}). Нужен ключ доступа, не статический API-ключ."
  exit 1
fi

copy_image() {
  local source_ref="$1"
  local dest_ref="$2"
  if skopeo inspect --policy "${WORK}/policy.json" --authfile "${WORK}/auth.json" "docker://${dest_ref}" >/dev/null 2>"${WORK}/dest.err"; then
    log_skip "${dest_ref}"
    return 0
  fi
  if ! skopeo inspect --policy "${WORK}/policy.json" --authfile "${WORK}/auth.json" "docker://${source_ref}" >/dev/null 2>"${WORK}/src.err"; then
    log_error "нет тега ${source_ref}"
    cat "${WORK}/src.err" >&2
    return 1
  fi
  log_do "${source_ref} -> ${dest_ref}"
  if ! skopeo copy --policy "${WORK}/policy.json" --authfile "${WORK}/auth.json" \
    --override-os linux --override-arch amd64 --retry-times 8 \
    "docker://${source_ref}" "docker://${dest_ref}"; then
    log_error "не скопирован ${source_ref}"
    return 1
  fi
  log_ok "${dest_ref}"
}

log_section "Зеркало образов в ${DEST_REGISTRY}"
FAILED=0
copy_image "dh-mirror.gitverse.ru/library/node:26-bookworm-slim" "${DEST_REGISTRY}/library/node:26-bookworm-slim" || FAILED=1
copy_image "dh-mirror.gitverse.ru/library/python:3.14-slim" "${DEST_REGISTRY}/library/python:3.14-slim" || FAILED=1
copy_image "dh-mirror.gitverse.ru/pgvector/pgvector:0.8.7-pg18" "${DEST_REGISTRY}/pgvector/pgvector:0.8.7-pg18" || FAILED=1
copy_image "dh-mirror.gitverse.ru/astral/uv:bookworm-slim" "${DEST_REGISTRY}/astral/uv:bookworm-slim" || FAILED=1
# Базовые образы провайдеров code_agent: mirror-prefix задаёт sandbox_guest.base_image_registry.
# dotnet (mcr.microsoft.com) зеркалом не покрывается: MCR недоступен через dh-mirror.
copy_image "dh-mirror.gitverse.ru/library/debian:trixie-slim" "${DEST_REGISTRY}/library/debian:trixie-slim" || FAILED=1
copy_image "dh-mirror.gitverse.ru/library/golang:1.27-trixie" "${DEST_REGISTRY}/library/golang:1.27-trixie" || FAILED=1
copy_image "dh-mirror.gitverse.ru/library/rust:1-slim-trixie" "${DEST_REGISTRY}/library/rust:1-slim-trixie" || FAILED=1
copy_image "dh-mirror.gitverse.ru/library/ruby:3.4-slim" "${DEST_REGISTRY}/library/ruby:3.4-slim" || FAILED=1
copy_image "dh-mirror.gitverse.ru/library/php:8-cli" "${DEST_REGISTRY}/library/php:8-cli" || FAILED=1
copy_image "dh-mirror.gitverse.ru/library/composer:2" "${DEST_REGISTRY}/library/composer:2" || FAILED=1
copy_image "dh-mirror.gitverse.ru/library/maven:3-eclipse-temurin-21" "${DEST_REGISTRY}/library/maven:3-eclipse-temurin-21" || FAILED=1
copy_image "dh-mirror.gitverse.ru/library/eclipse-temurin:21-jre" "${DEST_REGISTRY}/library/eclipse-temurin:21-jre" || FAILED=1
if [ "${FAILED}" != "0" ]; then
  log_error "зеркало не собрано"
  exit 1
fi
log_ok "зеркало собрано"
exit 0
