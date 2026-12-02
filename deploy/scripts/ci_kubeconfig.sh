#!/usr/bin/env bash
# Кладёт KUBECONFIG_B64 в ~/.kube/config и проверяет, что кластер отвечает.

set -euo pipefail

if [ -z "${KUBECONFIG_B64:-}" ]; then
  echo "::error title=Missing kubeconfig::Секрет KUBECONFIG_B64 пустой или не задан."
  exit 1
fi

mkdir -p "${HOME}/.kube"
if ! printf '%s' "${KUBECONFIG_B64}" | base64 -d > "${HOME}/.kube/config"; then
  echo "::error::KUBECONFIG_B64 не декодируется как base64."
  exit 1
fi
if [ ! -s "${HOME}/.kube/config" ]; then
  echo "::error::После base64 -d файл kubeconfig пустой."
  exit 1
fi
chmod 600 "${HOME}/.kube/config"
if ! kubectl config get-contexts -o name 2>/dev/null | grep -q .; then
  echo "::error::В kubeconfig нет контекстов."
  exit 1
fi
kubectl config current-context
kubectl get nodes -o wide
