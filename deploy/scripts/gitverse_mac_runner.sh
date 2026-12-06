#!/usr/bin/env bash
# Поднимает локальный раннер GitVerse linnex-mac на этом ноутбуке.
# Runner нужен только для предсборки test-compose image в linnex.cr.cloud.ru.
# Production deploy остаётся make prod и от этого ноутбука не зависит; offline
# runner не блокирует разработчика, потому что make test-up умеет local build.
# Job сборки идёт на хосте Docker Desktop и пушит linux/amd64.
# Повторный запуск не регистрирует раннер заново.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=_common.sh
source "$SCRIPT_DIR/_common.sh"

require_command docker || exit 1
require_command curl || exit 1
require_command python3 || exit 1
require_command security || exit 1

DATA="${HOME}/Library/Application Support/linnex-gitverse-runner"
IMAGE="linnex-gitverse-runner:4.1.0"
CONTAINER="linnex-gitverse-runner"
DOCKER_CLI_URL="https://download.docker.com/linux/static/stable/x86_64/docker-27.5.1.tgz"
BUILDX_URL="https://github.com/docker/buildx/releases/download/v0.19.3/buildx-v0.19.3.linux-amd64"

mkdir -p "${DATA}/src/cli-plugins"

if [ ! -x "${DATA}/src/docker" ]; then
  log_do "docker cli"
  curl -fsSL "${DOCKER_CLI_URL}" -o "${DATA}/src/docker.tgz"
  tar -xzf "${DATA}/src/docker.tgz" -C "${DATA}/src" docker/docker
  mv "${DATA}/src/docker/docker" "${DATA}/src/docker.bin"
  rmdir "${DATA}/src/docker"
  mv "${DATA}/src/docker.bin" "${DATA}/src/docker"
  chmod 755 "${DATA}/src/docker"
  rm -f "${DATA}/src/docker.tgz"
else
  log_skip "docker cli"
fi

if [ ! -x "${DATA}/src/cli-plugins/docker-buildx" ]; then
  log_do "docker buildx"
  curl -fsSL "${BUILDX_URL}" -o "${DATA}/src/cli-plugins/docker-buildx"
  chmod 755 "${DATA}/src/cli-plugins/docker-buildx"
else
  log_skip "docker buildx"
fi

cat > "${DATA}/src/Dockerfile" <<'EOF'
FROM gitverse.ru/gitverse/act-runner:4.1.0
RUN apk add --no-cache python3 curl ca-certificates nodejs \
 && git config --system http.version HTTP/1.1 \
 && git config --system http.postBuffer 524288000
COPY docker /usr/local/bin/docker
COPY cli-plugins/docker-buildx /usr/local/lib/docker/cli-plugins/docker-buildx
RUN chmod 755 /usr/local/bin/docker /usr/local/lib/docker/cli-plugins/docker-buildx
EOF

log_do "образ раннера"
docker build --platform linux/amd64 -t "${IMAGE}" "${DATA}/src"

mkdir -p "${HOME}/linnex-runner-work"
cat > "${DATA}/config.yaml" <<EOF
log:
  level: info
runner:
  file: /data/.runner
  capacity: 1
  timeout: 6h
  shutdown_timeout: 30s
  fetch_interval: 2s
  labels:
    - linnex-mac:host
  envs:
    HOST_SSH: ${HOME}/.ssh
host:
  workdir_parent: ${HOME}/linnex-runner-work
EOF

if [ ! -s "${DATA}/.runner" ]; then
  log_do "регистрация linnex-mac"
  API_TOKEN="$(security find-generic-password -s gitverse-api -a zambas -w)"
  if [ -z "${API_TOKEN}" ]; then
    log_error "пустой токен gitverse-api"
    exit 1
  fi
  python3 - "${DATA}/registration-token" "${API_TOKEN}" <<'PY'
import json
import sys
import urllib.request
from pathlib import Path

dest, api_token = sys.argv[1], sys.argv[2]
request = urllib.request.Request(
    "https://api.gitverse.ru/repos/zambas/agent-lab/actions/runners/registration-token",
    method="POST",
    headers={
        "Authorization": f"Bearer {api_token}",
        "Accept": "application/vnd.gitverse.object+json;version=1",
    },
)
with urllib.request.urlopen(request, timeout=30) as response:
    payload = json.load(response)
token = payload.get("token")
if not isinstance(token, str) or not token:
    raise SystemExit("пустой токен регистрации")
path = Path(dest)
path.write_text(token)
path.chmod(0o600)
PY
  unset API_TOKEN
else
  log_skip "регистрация linnex-mac"
  rm -f "${DATA}/registration-token"
fi

if docker ps -a --format '{{.Names}}' | grep -qx "${CONTAINER}"; then
  log_do "перезапуск ${CONTAINER}"
  docker rm -f "${CONTAINER}" >/dev/null
fi

docker run -d \
  --name "${CONTAINER}" \
  --restart unless-stopped \
  --platform linux/amd64 \
  -v /var/run/docker.sock:/var/run/docker.sock \
  -v "${DATA}:/data" \
  -v "${HOME}/linnex-runner-work:${HOME}/linnex-runner-work" \
  -e INSTANCE_URL=https://gitverse.ru \
  -e RUNNER_NAME=linnex-mac \
  -e RUNNER_LABELS=linnex-mac:host \
  -e CONFIG_FILE=/data/config.yaml \
  -e RUNNER_REGISTRATION_TOKEN_FILE=/data/registration-token \
  "${IMAGE}" >/dev/null

for _ in 1 2 3 4 5 6 7 8 9 10; do
  if [ -s "${DATA}/.runner" ]; then
    break
  fi
  sleep 2
done
rm -f "${DATA}/registration-token"
if [ ! -s "${DATA}/.runner" ]; then
  log_error "раннер не зарегистрировался"
  docker logs "${CONTAINER}" 2>&1 | awk '!/token/ {print}' | tail -30 >&2
  exit 1
fi
log_ok "раннер linnex-mac запущен"
exit 0
