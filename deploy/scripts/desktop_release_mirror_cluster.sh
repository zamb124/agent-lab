#!/usr/bin/env bash
# Mirror Linnex Desktop release assets в платформенный SeaweedFS через временный kubectl port-forward.
# Используется desktop-release workflow: object storage не выставлен наружу, поэтому GitHub runner
# ходит в ClusterIP service только через Kubernetes API. Скрипт безопасен к повторному запуску:
# mirror перезаписывает immutable objects теми же байтами и обновляет latest/ атомарно на уровне manifest.

set -euo pipefail
source "$(dirname "$0")/_common.sh"

if [ "$#" -lt 3 ]; then
  log_error "usage: $0 <source-dir> <version> <public-base-url> [extra mirror args...]"
  exit 2
fi

SOURCE_DIR="$1"
VERSION="$2"
PUBLIC_BASE_URL="$3"
shift 3

require_command kubectl
require_command python3
require_command uv

if [ -z "${S3_ACCESS_KEY:-}" ] || [ -z "${S3_SECRET_KEY:-}" ]; then
  log_error "Нужны env S3_ACCESS_KEY и S3_SECRET_KEY платформенного object storage"
  exit 1
fi

NAMESPACE="${K8S_NAMESPACE:-platform}"
SERVICE="${DESKTOP_RELEASE_S3_SERVICE:-seaweedfs}"
REMOTE_PORT="${DESKTOP_RELEASE_S3_REMOTE_PORT:-8333}"
BUCKET="${DESKTOP_RELEASE_S3_BUCKET:-platform}"
REGION="${DESKTOP_RELEASE_S3_REGION:-us-east-1}"

if ! kubectl get service "$SERVICE" -n "$NAMESPACE" >/dev/null 2>&1; then
  log_error "Service $NAMESPACE/$SERVICE не найден; некуда зеркалировать desktop release"
  exit 1
fi

LOCAL_PORT="$(python3 - <<'PY'
import socket

with socket.socket() as sock:
    sock.bind(("127.0.0.1", 0))
    print(sock.getsockname()[1])
PY
)"
PF_LOG="$(mktemp "${TMPDIR:-/tmp}/desktop-release-port-forward.XXXXXXXX")"

kubectl port-forward -n "$NAMESPACE" "service/$SERVICE" "${LOCAL_PORT}:${REMOTE_PORT}" >"$PF_LOG" 2>&1 &
PF_PID=$!

cleanup() {
  kill "$PF_PID" 2>/dev/null || :
  wait "$PF_PID" 2>/dev/null || :
  rm -f "$PF_LOG"
}
trap cleanup EXIT

python3 - "$LOCAL_PORT" <<'PY'
import socket
import sys
import time

port = int(sys.argv[1])
deadline = time.monotonic() + 20
while time.monotonic() < deadline:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            raise SystemExit(0)
    except OSError:
        time.sleep(0.2)
raise SystemExit("port-forward object storage не поднялся за 20 секунд")
PY

if ! kill -0 "$PF_PID" 2>/dev/null; then
  log_error "kubectl port-forward завершился сразу после старта"
  sed -n '1,80p' "$PF_LOG" >&2
  exit 1
fi

log_info "Object storage tunnel: 127.0.0.1:${LOCAL_PORT} → ${NAMESPACE}/${SERVICE}:${REMOTE_PORT}"

export DESKTOP_RELEASE_S3_ENDPOINT_URL="http://127.0.0.1:${LOCAL_PORT}"
export DESKTOP_RELEASE_S3_REGION="$REGION"
export DESKTOP_RELEASE_S3_BUCKET="$BUCKET"
export DESKTOP_RELEASE_S3_PROVIDER="seaweedfs"
export DESKTOP_RELEASE_S3_ACCESS_KEY_ID="$S3_ACCESS_KEY"
export DESKTOP_RELEASE_S3_SECRET_ACCESS_KEY="$S3_SECRET_KEY"

uv run python -m scripts.build.desktop_release_mirror \
  --source-dir "$SOURCE_DIR" \
  --version "$VERSION" \
  --public-base-url "$PUBLIC_BASE_URL" \
  "$@"
