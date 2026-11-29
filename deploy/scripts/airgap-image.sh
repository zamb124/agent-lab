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

# Канал раннер→нода шейпится per-connection (замерено 2026-11-29: один поток проседает
# до ~58KB/s на длинных передачах, агрегат параллельных потоков масштабируется линейно).
# Поэтому перенос — чанкованный параллельный: save в файл → split → N параллельных scp →
# сборка на ноде → sha256-проверка целостности → импорт. Без проверки хэша перенос
# недоказуем и не имеет права считаться завершённым.
PARALLEL_STREAMS=6

for REF in ${IMAGE_REF}; do
  echo "airgap-image: pull ${REF} на раннере"
  docker pull --quiet "${REF}"

  # Дедупликация по digest — content-addressed, не тег: если содержимое уже на ноде
  # с тем же digest, перенос не нужен в принципе (GPU-образ ~8.7GB).
  REF_DIGEST=$(docker inspect --format '{{index .RepoDigests 0}}' "${REF}" 2>/dev/null | sed 's/.*@//' || true)
  if [ -n "${REF_DIGEST}" ] && ssh ${SSH_OPTS} "${SSH_USER}@${MASTER_HOST_IP}"     "microk8s ctr images ls 2>/dev/null | grep -q '${REF_DIGEST}'"; then
    echo "airgap-image: ${REF} уже на ноде с digest ${REF_DIGEST:7:16}... — перенос пропущен, устанавливаю только тег"
    NODE_TAGGED=$(ssh ${SSH_OPTS} "${SSH_USER}@${MASTER_HOST_IP}"       "microk8s ctr images ls 2>/dev/null | grep -c '${REF}' || true")
    if [ "${NODE_TAGGED}" = "0" ]; then
      SOURCE_REF=$(ssh ${SSH_OPTS} "${SSH_USER}@${MASTER_HOST_IP}"         "microk8s ctr images ls 2>/dev/null | grep '${REF_DIGEST}' | head -1 | awk '{print \$1}'")
      ssh ${SSH_OPTS} "${SSH_USER}@${MASTER_HOST_IP}" "microk8s ctr images tag '${SOURCE_REF}' '${REF}'"
      echo "airgap-image: тег ${REF} установлен на существующее содержимое (digest доказан)"
    fi
    continue
  fi

  LOCAL_ARCHIVE="${WORK}/$(printf '%s' "${REF##*/}" | tr ':/' '-').tar.gz"
  echo "airgap-image: docker save+gzip в локальный файл"
  docker save "${REF}" | gzip -1 > "${LOCAL_ARCHIVE}"
  SIZE=$(stat -c %s "${LOCAL_ARCHIVE}")
  SHA=$(sha256sum "${LOCAL_ARCHIVE}" | awk '{print $1}')
  CHUNK_SIZE=$(( (SIZE + PARALLEL_STREAMS - 1) / PARALLEL_STREAMS ))
  echo "airgap-image: ${SIZE} байт → чанки по ${CHUNK_SIZE} в ${PARALLEL_STREAMS} параллельных потоков"

  CHUNK_DIR="${WORK}/chunks"
  mkdir -p "${CHUNK_DIR}"
  rm -f "${CHUNK_DIR}"/chunk_*
  split -b "${CHUNK_SIZE}" -d "${LOCAL_ARCHIVE}" "${CHUNK_DIR}/chunk_"

  REMOTE_WORK="/tmp/airgap-work-$(printf '%s' "${REF##*/}" | tr ':/' '-')"
  ssh ${SSH_OPTS} "${SSH_USER}@${MASTER_HOST_IP}" "rm -rf '${REMOTE_WORK}' && mkdir -p '${REMOTE_WORK}'"

  for CHUNK_FILE in "${CHUNK_DIR}"/chunk_*; do
    scp ${SSH_OPTS} -q "${CHUNK_FILE}" "${SSH_USER}@${MASTER_HOST_IP}:${REMOTE_WORK}/" &
  done
  wait

  echo "airgap-image: сборка, проверка sha256 и импорт на ноде"
  ssh ${SSH_OPTS} "${SSH_USER}@${MASTER_HOST_IP}" "
    set -e
    cat ${REMOTE_WORK}/chunk_* > ${REMOTE_WORK}/image.tar.gz
    echo '${SHA}  ${REMOTE_WORK}/image.tar.gz' | sha256sum -c -
    microk8s ctr images import ${REMOTE_WORK}/image.tar.gz
    rm -rf '${REMOTE_WORK}'
  "
  rm -f "${LOCAL_ARCHIVE}" "${CHUNK_DIR}"/chunk_*
  echo "airgap-image: OK — ${REF} на ноде, целостность доказана sha256"
done
