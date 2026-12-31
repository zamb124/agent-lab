#!/usr/bin/env bash
# Без параметров синхронизирует доступ к реестру образов для linnex-mac.
# --router синхронизирует ключи моделей из локального конфига, в том числе по одному.
# --sber загружает только комплект входа в Linnex из закрытого conf.local.json.
# Авторизация GitVerse через связку ключей macOS. Значения не выводим.
set +x
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=_common.sh
source "$SCRIPT_DIR/_common.sh"

case "$#:${1:-}" in
  0:|1:--router|2:--router|1:--sber) ;;
  *) log_error "Использование: $0 [--router [provider] | --sber]"; exit 2 ;;
esac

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
  local code
  if [ ! -s "${file}" ]; then
    log_error "${name}: пустой файл значения"
    return 1
  fi
  log_do "${name}"
  # Передаём значение в теле формы. URL, аргументы процесса и логи не содержат ключа.
  code="$(printf 'Authorization: Bearer %s\n' "$TOKEN" | curl -q --http1.1 -s --max-time 30 \
    -o /dev/null -w '%{http_code}' -X PUT -H @- \
    -H "Accept: application/vnd.gitverse.object+json;version=1" \
    -H "Content-Type: application/x-www-form-urlencoded" --data-urlencode "value@${file}" \
    "https://api.gitverse.ru/repos/${OWNER}/${REPO}/actions/secrets/${name}")" || {
      log_error "${name}: нет подтверждения GitVerse"
      return 1
    }
  case "${code}" in
    200|201|204)
      log_ok "${name}"
      return 0
      ;;
  esac
  log_error "${name} HTTP ${code}"
  return 1
}

log_section "GitVerse CI secrets"
FAILED=0

if [ "${1:-}" = "--sber" ]; then
  require_command uv || exit 1
  cd "$SCRIPT_DIR/../.."
  uv run python -m deploy.scripts.sber_credentials --gitverse-dir "$WORK"
  for file in "$WORK"/AUTH_SBER_*; do
    put_secret "$(basename "$file")" "$file" || FAILED=1
  done
  print_summary
  exit "$FAILED"
fi

if [ "${1:-}" = "--router" ]; then
  cd "$SCRIPT_DIR/../.."
  python3 -m deploy.scripts.platform_secrets --gitverse-dir "$WORK" "${2-all}"
  for file in "$WORK"/LLM__*__API_KEY; do
    put_secret "$(basename "$file")" "$file" || FAILED=1
  done
  print_summary
  exit "$FAILED"
fi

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

put_secret CLOUD_RU_KEY_ID "${WORK}/cloud_ru_key_id" || FAILED=1
put_secret CLOUD_RU_KEY_SECRET "${WORK}/cloud_ru_key_secret" || FAILED=1

print_summary
exit "${FAILED}"
