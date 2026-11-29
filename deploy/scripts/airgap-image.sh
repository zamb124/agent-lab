#!/usr/bin/env bash
# Airgap-перенос релизного образа на master-ноду, минуя троттлинг ghcr→нода.
#
# Замерено на проде (2026-11-29): нода качает слои с ghcr.io со скоростью ~500KB/s
# (слой 3.8GB — 2+ часа, деплои падают по timeout), при этом runner GitHub качает
# тот же образ на гигабите за минуты, а inbound-канал ноды по SCP/SSH не троттлится.
# Поэтому: pull на раннере → docker save|gzip → scp на ноду → ctr import в k8s.io.
#
# Запуск: SERVER_SSH_KEY=... bash deploy/scripts/airgap-image.sh ghcr.io/zamb124/agent-lab:<tag>
# Идемпотентен: повторный импорт тех же слоёв — no-op. После импорта prepull-pod
# стартует за секунды (образ уже в containerd), helm rollout не ждёт скачивание.

set -euo pipefail

IMAGE_REF="${*:-${IMAGE_REF:-}}"
MASTER_HOST_IP="${MASTER_HOST_IP:-77.91.94.127}"
SSH_USER="${MASTER_SSH_USER:-root}"

if [ -z "${IMAGE_REF}" ]; then
  echo "airgap-image: нужен IMAGE_REF (ghcr.io/zamb124/agent-lab:<tag>)" >&2
  exit 1
fi
if [ -z "${SERVER_SSH_KEY:-}" ]; then
  echo "airgap-image: нет SERVER_SSH_KEY в окружении" >&2
  exit 1
fi

WORK="$(mktemp -d)"
trap 'rm -rf "${WORK}"' EXIT

printf '%s\n' "${SERVER_SSH_KEY}" > "${WORK}/ssh_key"
chmod 600 "${WORK}/ssh_key"
SSH_OPTS="-i ${WORK}/ssh_key -o StrictHostKeyChecking=accept-new -o ConnectTimeout=10"

if [ -n "${GHCR_TOKEN:-}" ] && [ -n "${GHCR_USER:-}" ]; then
  echo "${GHCR_TOKEN}" | docker login ghcr.io -u "${GHCR_USER}" --password-stdin >/dev/null 2>&1 || true
fi

for REF in ${IMAGE_REF}; do
  echo "airgap-image: pull ${REF} на раннере"
  docker pull --quiet "${REF}"

  echo "airgap-image: save+gzip+ssh → ${SSH_USER}@${MASTER_HOST_IP} (стриминг без локального файла)"
  ARCHIVE="/tmp/airgap-$(printf '%s' "${REF##*/}" | tr ':/' '-').tar.gz"
  docker save "${REF}" | gzip -1 | ssh ${SSH_OPTS} "${SSH_USER}@${MASTER_HOST_IP}" \
    "cat > ${ARCHIVE} && microk8s ctr -n k8s.io images import ${ARCHIVE} && rm -f ${ARCHIVE}"
  echo "airgap-image: OK — ${REF} на ноде"
done
