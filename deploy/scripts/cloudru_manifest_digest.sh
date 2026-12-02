#!/usr/bin/env bash
# Печатает Docker-Content-Digest тега latest в linnex.cr.cloud.ru.
# Аргумент — имя репозитория, например agent-lab-base.

set -euo pipefail

repo="${1:-}"
if [ -z "${repo}" ]; then
  echo "нужно имя репозитория, например agent-lab-base" >&2
  exit 1
fi
if [ -z "${CLOUD_RU_KEY_ID:-}" ] || [ -z "${CLOUD_RU_KEY_SECRET:-}" ]; then
  echo "пустой CLOUD_RU_KEY_ID или CLOUD_RU_KEY_SECRET" >&2
  exit 1
fi

hdr="$(curl -fsSI -u "${CLOUD_RU_KEY_ID}:${CLOUD_RU_KEY_SECRET}" \
  -H "Accept: application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json, application/vnd.docker.distribution.manifest.v2+json" \
  "https://linnex.cr.cloud.ru/v2/${repo}/manifests/latest")"
digest="$(printf '%s\n' "${hdr}" | awk 'tolower($1)=="docker-content-digest:" {print $2; exit}' | tr -d '\r')"
if [ -z "${digest}" ]; then
  echo "нет docker-content-digest у ${repo}:latest" >&2
  exit 1
fi
printf '%s\n' "${digest}"
