#!/usr/bin/env bash
# Airgap-перенос релизного образа на master-ноду, минуя троттлинг ghcr→нода.
#
# Замерено на проде (2026-11-29): нода качает слои с ghcr.io со скоростью ~500KB/s
# (слой 3.8GB — 2+ часа, деплои падают по timeout), при этом runner GitHub качает
# тот же образ на гигабите за минуты, а inbound-канал ноды шейпится per-connection:
# одиночный поток проседает до ~58KB/s, агрегат параллельных потоков масштабируется
# линейно. Поэтому: pull на раннере → save|gzip → split → параллельный rsync чанков
# (--partial — докачка при обрыве) → detached сборка+sha256+ctr import на ноде
# (nohup + polling — ssh-обрыв раннера не убивает импорт).
#
# Дедупликация content-addressed, два ключа:
# - registry digest (RepoDigests) — быстрый путь для образов, которые нода тянула
#   из registry напрямую: digest сохраняется в containerd;
# - config digest (.Id) — главный путь: при импорте из docker-save tar манифест
#   синтезируется заново и registry digest теряется, но config json копируется
#   байт-в-байт, поэтому его sha256 инвариантен и присутствует в content-store
#   ноды после любого успешного импорта. Хит требует и config в content-store,
#   и тег в images — иначе перенос идёт честно заново.
#
# Запуск: SERVER_SSH_KEY=... bash deploy/scripts/airgap-image.sh ghcr.io/zamb124/agent-lab:<tag>
# Идемпотентен: повторный прогон для уже импортированного содержимого — no-op,
# helm rollout стартует сразу (prepull-pod не ждёт скачивание).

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

PARALLEL_STREAMS=6

node_ssh() {
  ssh ${SSH_OPTS} "${SSH_USER}@${MASTER_HOST_IP}" "$@"
}

for REF in ${IMAGE_REF}; do
  echo "airgap-image: pull ${REF} на раннере"
  docker pull --quiet "${REF}"

  REF_DIGEST=$(docker inspect --format '{{index .RepoDigests 0}}' "${REF}" 2>/dev/null | sed 's/.*@//' || true)
  CONFIG_DIGEST=$(docker inspect --format '{{.Id}}' "${REF}" 2>/dev/null || true)

  SKIP_REASON=""
  if [ -n "${REF_DIGEST}" ] && node_ssh "microk8s ctr images ls 2>/dev/null | grep -q '${REF_DIGEST}'"; then
    SKIP_REASON="registry digest ${REF_DIGEST:7:16}..."
  elif [ -n "${CONFIG_DIGEST}" ] \
    && node_ssh "microk8s ctr content ls 2>/dev/null | grep -q '${CONFIG_DIGEST}'" \
    && node_ssh "microk8s ctr images ls 2>/dev/null | grep -q '${REF}'"; then
    SKIP_REASON="config digest ${CONFIG_DIGEST:7:16}... + тег на ноде"
  fi

  if [ -n "${SKIP_REASON}" ]; then
    echo "airgap-image: ${REF} уже на ноде (${SKIP_REASON}) — перенос пропущен"
    continue
  fi

  LOCAL_ARCHIVE="${WORK}/$(printf '%s' "${REF##*/}" | tr ':/' '-').tar.gz"
  echo "airgap-image: docker save+gzip в локальный файл"
  docker save "${REF}" | gzip -1 > "${LOCAL_ARCHIVE}"
  SIZE=$(stat -c %s "${LOCAL_ARCHIVE}" 2>/dev/null || stat -f %z "${LOCAL_ARCHIVE}")
  SHA=$(sha256sum "${LOCAL_ARCHIVE}" | awk '{print $1}')
  CHUNK_SIZE=$(( (SIZE + PARALLEL_STREAMS - 1) / PARALLEL_STREAMS ))
  echo "airgap-image: ${SIZE} байт → чанки по ${CHUNK_SIZE} в ${PARALLEL_STREAMS} параллельных потоков"

  CHUNK_DIR="${WORK}/chunks"
  mkdir -p "${CHUNK_DIR}"
  rm -f "${CHUNK_DIR}"/chunk_*
  split -b "${CHUNK_SIZE}" -d "${LOCAL_ARCHIVE}" "${CHUNK_DIR}/chunk_"

  REMOTE_WORK="/tmp/airgap-work-$(printf '%s' "${REF##*/}" | tr ':/' '-')"
  node_ssh "mkdir -p '${REMOTE_WORK}'"

  # rsync --partial: обрыв одного потока докачивается с места разрыва при повторе,
  # а не с нуля. Цикл до трёх попыток с верификацией суммарного размера на ноде.
  TRANSFER_OK=0
  for ATTEMPT in 1 2 3; do
    echo "airgap-image: rsync чанков, попытка ${ATTEMPT}"
    for CHUNK_FILE in "${CHUNK_DIR}"/chunk_*; do
      rsync --partial -e "ssh ${SSH_OPTS}" -q "${CHUNK_FILE}" "${SSH_USER}@${MASTER_HOST_IP}:${REMOTE_WORK}/" &
    done
    wait || true
    REMOTE_SIZE=$(node_ssh "stat -c %s ${REMOTE_WORK}/chunk_* 2>/dev/null | awk '{s+=\$1} END {print s+0}'" || echo 0)
    echo "airgap-image: на ноде ${REMOTE_SIZE} из ${SIZE} байт"
    if [ "${REMOTE_SIZE}" = "${SIZE}" ]; then
      TRANSFER_OK=1
      break
    fi
  done
  if [ "${TRANSFER_OK}" != "1" ]; then
    echo "airgap-image: FAIL — чанки не переданы полностью после 3 попыток" >&2
    exit 1
  fi

  # Сборка+проверка+импорт — detached на ноде: ssh-обрыв раннера не убивает импорт.
  # Раннер опрашивает маркеры .done/.failed.
  cat > "${WORK}/assemble.sh" <<EOS
#!/bin/bash
set -e
cd "${REMOTE_WORK}"
cat chunk_* > image.tar.gz
echo '${SHA}  image.tar.gz' | sha256sum -c -
microk8s ctr images import image.tar.gz
rm -f chunk_* image.tar.gz assemble.sh
touch .done
EOS
  scp ${SSH_OPTS} -q "${WORK}/assemble.sh" "${SSH_USER}@${MASTER_HOST_IP}:${REMOTE_WORK}/assemble.sh"
  node_ssh "rm -f '${REMOTE_WORK}/.done' '${REMOTE_WORK}/.failed' '${REMOTE_WORK}/assemble.log'; \
    nohup bash -c 'bash ${REMOTE_WORK}/assemble.sh > ${REMOTE_WORK}/assemble.log 2>&1 || touch ${REMOTE_WORK}/.failed' \
    </dev/null >/dev/null 2>&1 &"
  echo "airgap-image: сборка+sha256+импорт запущены detached, опрашиваю маркеры"

  IMPORT_STATUS="running"
  for _ in $(seq 1 120); do
    IMPORT_STATUS=$(node_ssh "if [ -f '${REMOTE_WORK}/.done' ]; then echo done; elif [ -f '${REMOTE_WORK}/.failed' ]; then echo failed; else echo running; fi" 2>/dev/null || echo running)
    if [ "${IMPORT_STATUS}" != "running" ]; then
      break
    fi
    sleep 10
  done

  if [ "${IMPORT_STATUS}" != "done" ]; then
    echo "airgap-image: FAIL — импорт не завершился (status=${IMPORT_STATUS}), лог с ноды:" >&2
    node_ssh "cat '${REMOTE_WORK}/assemble.log' 2>/dev/null" >&2 || true
    exit 1
  fi

  node_ssh "rm -rf '${REMOTE_WORK}'"
  rm -f "${LOCAL_ARCHIVE}" "${CHUNK_DIR}"/chunk_*
  echo "airgap-image: OK — ${REF} на ноде, целостность доказана sha256"
done
