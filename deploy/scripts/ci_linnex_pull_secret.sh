#!/usr/bin/env bash
# Namespace platform и docker-registry Secret linnex-cr-pull. Повторный запуск обновляет ключ.

set -euo pipefail

ns="${K8S_NAMESPACE:-platform}"
if [ -z "${CLOUD_RU_KEY_ID:-}" ] || [ -z "${CLOUD_RU_KEY_SECRET:-}" ]; then
  echo "пустой CLOUD_RU_KEY_ID или CLOUD_RU_KEY_SECRET" >&2
  exit 1
fi

kubectl create namespace "${ns}" --dry-run=client -o yaml | kubectl apply -f -
kubectl create secret docker-registry linnex-cr-pull \
  --namespace "${ns}" \
  --docker-server=linnex.cr.cloud.ru \
  --docker-username="${CLOUD_RU_KEY_ID}" \
  --docker-password="${CLOUD_RU_KEY_SECRET}" \
  --dry-run=client -o yaml | kubectl apply -f -
