#!/usr/bin/env bash
# Записывает в GitVerse secrets, которые нужны runner'у linnex-mac для push
# test-compose image в linnex.cr.cloud.ru.
# Значения берутся из окружения или связки ключей cloudru-linnex. В лог попадают
# только имена. Токен API — связка ключей macOS, service gitverse-api, account zambas.
# Повторный запуск перезаписывает те же два имени.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=_common.sh
source "$SCRIPT_DIR/_common.sh"

require_command curl || exit 1
require_command python3 || exit 1
require_command security || exit 1

OWNER="zambas"
REPO="agent-lab"
KEYCHAIN_SERVICE="gitverse-api"

if ! TOKEN="$(security find-generic-password -s "${KEYCHAIN_SERVICE}" -a "${OWNER}" -w)"; then
  log_error "в связке ключей нет ${KEYCHAIN_SERVICE} для ${OWNER}"
  exit 1
fi
if [ -z "${TOKEN}" ]; then
  log_error "пустой токен ${KEYCHAIN_SERVICE}"
  exit 1
fi

umask 077
WORK="$(mktemp -d)"
trap 'rm -rf "${WORK}"' EXIT

put_secret() {
  local name="$1"
  local file="$2"
  local body code message
  if [ ! -s "${file}" ]; then
    log_error "${name}: пустой файл значения"
    return 1
  fi
  log_do "${name}"
  body="${WORK}/response.json"
  code="$(curl --http1.1 -sS -o "${body}" -w '%{http_code}' -X PUT \
    -H "Authorization: Bearer ${TOKEN}" \
    -H "Accept: application/vnd.gitverse.object+json;version=1" \
    -G --data-urlencode "value@${file}" \
    "https://api.gitverse.ru/repos/${OWNER}/${REPO}/actions/secrets/${name}")"
  case "${code}" in
    200|201|204)
      log_ok "${name}"
      return 0
      ;;
  esac
  message="$(python3 - "${body}" <<'PY'
import json
import sys
from pathlib import Path

payload = json.loads(Path(sys.argv[1]).read_text())
error = payload.get("error")
if isinstance(error, dict):
    text = error.get("message")
    if isinstance(text, str):
        sys.stdout.write(text)
PY
)"
  log_error "${name} HTTP ${code} ${message}"
  return 1
}

log_section "GitVerse CI secrets"

CLOUD_RU_SERVICE="cloudru-linnex"
CLOUD_RU_KEY_ID="${CLOUD_RU_KEY_ID:-}"
CLOUD_RU_KEY_SECRET="${CLOUD_RU_KEY_SECRET:-}"
if [ -z "${CLOUD_RU_KEY_ID}" ]; then
  if ! CLOUD_RU_KEY_ID="$(security find-generic-password -s "${CLOUD_RU_SERVICE}" -a key-id -w)"; then
    log_error "в связке ключей нет ${CLOUD_RU_SERVICE} key-id"
    exit 1
  fi
fi
if [ -z "${CLOUD_RU_KEY_SECRET}" ]; then
  if ! CLOUD_RU_KEY_SECRET="$(security find-generic-password -s "${CLOUD_RU_SERVICE}" -a key-secret -w)"; then
    log_error "в связке ключей нет ${CLOUD_RU_SERVICE} key-secret"
    exit 1
  fi
fi
printf '%s' "${CLOUD_RU_KEY_ID}" > "${WORK}/cloud_ru_key_id"
printf '%s' "${CLOUD_RU_KEY_SECRET}" > "${WORK}/cloud_ru_key_secret"
unset CLOUD_RU_KEY_ID CLOUD_RU_KEY_SECRET

FAILED=0
put_secret CLOUD_RU_KEY_ID "${WORK}/cloud_ru_key_id" || FAILED=1
put_secret CLOUD_RU_KEY_SECRET "${WORK}/cloud_ru_key_secret" || FAILED=1

print_summary
exit "${FAILED}"
