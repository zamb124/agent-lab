#!/usr/bin/env bash
# Записывает в GitVerse секреты, без которых облачный деплой не пушит образы и не заливает их на master.
# Значения берутся из gh, Secret ghcr-agent-lab-pull и ~/.ssh/id_ed25519. В лог попадают только имена.
#
# Токен API — связка ключей macOS, service gitverse-api, account zambas.
# Повторный запуск перезаписывает те же четыре имени.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=_common.sh
source "$SCRIPT_DIR/_common.sh"

require_command curl || exit 1
require_command python3 || exit 1
require_command gh || exit 1
require_command security || exit 1
require_command ssh || exit 1

MASTER_HOST_IP="${MASTER_HOST_IP:-77.91.94.127}"
SSH_USER="${MASTER_SSH_USER:-root}"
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

gh auth token > "${WORK}/ghcr_token"
python3 - "${WORK}/ghcr_token" <<'PY'
import sys
from pathlib import Path

path = Path(sys.argv[1])
path.write_text(path.read_text().strip())
PY

ssh -o BatchMode=yes -o ConnectTimeout=15 "${SSH_USER}@${MASTER_HOST_IP}" \
  'export PATH=/snap/bin:$PATH; microk8s kubectl -n platform get secret ghcr-agent-lab-pull -o json' \
  > "${WORK}/pull.json"
python3 - "${WORK}/pull.json" "${WORK}/pull_user" "${WORK}/pull_token" <<'PY'
import base64
import json
import sys
from pathlib import Path

secret = json.loads(Path(sys.argv[1]).read_text())
raw = secret["data"][".dockerconfigjson"]
config = json.loads(base64.b64decode(raw))
auth = config["auths"]["ghcr.io"]["auth"]
decoded = base64.b64decode(auth).decode()
username, token = decoded.split(":", 1)
if not username or not token:
    sys.stderr.write("ghcr-agent-lab-pull: пустой логин или токен\n")
    sys.exit(1)
Path(sys.argv[2]).write_text(username)
Path(sys.argv[3]).write_text(token)
PY

SSH_KEY="${HOME}/.ssh/id_ed25519"
if [ ! -s "${SSH_KEY}" ]; then
  log_error "нет ${SSH_KEY}"
  exit 1
fi

FAILED=0
put_secret GHCR_TOKEN "${WORK}/ghcr_token" || FAILED=1
put_secret GHCR_PULL_USERNAME "${WORK}/pull_user" || FAILED=1
put_secret GHCR_PULL_TOKEN "${WORK}/pull_token" || FAILED=1
put_secret SERVER_SSH_KEY "${SSH_KEY}" || FAILED=1

CLOUD_RU_SERVICE="cloudru-linnex"
if ! CLOUD_RU_KEY_ID="$(security find-generic-password -s "${CLOUD_RU_SERVICE}" -a key-id -w)"; then
  log_error "в связке ключей нет ${CLOUD_RU_SERVICE} key-id"
  exit 1
fi
if ! CLOUD_RU_KEY_SECRET="$(security find-generic-password -s "${CLOUD_RU_SERVICE}" -a key-secret -w)"; then
  log_error "в связке ключей нет ${CLOUD_RU_SERVICE} key-secret"
  exit 1
fi
printf '%s' "${CLOUD_RU_KEY_ID}" > "${WORK}/cloud_ru_key_id"
printf '%s' "${CLOUD_RU_KEY_SECRET}" > "${WORK}/cloud_ru_key_secret"
unset CLOUD_RU_KEY_ID CLOUD_RU_KEY_SECRET
put_secret CLOUD_RU_KEY_ID "${WORK}/cloud_ru_key_id" || FAILED=1
put_secret CLOUD_RU_KEY_SECRET "${WORK}/cloud_ru_key_secret" || FAILED=1

print_summary
exit "${FAILED}"
