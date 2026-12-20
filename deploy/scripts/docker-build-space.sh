#!/usr/bin/env bash
# Host Docker only. No Kubernetes images, containers, logs, volumes or backups.
# Usage: bash deploy/scripts/docker-build-space.sh <repository:short-sha> [--apply]
# shellcheck source=deploy/scripts/_common.sh
source "$(dirname "$0")/_common.sh"
set -euo pipefail

ref="${1:-}"
if [[ ! "$ref" =~ ^(ghcr\.io/zamb124|linnex\.cr\.cloud\.ru)/(agent-lab(-gpu)?):([0-9a-f]{7})$ ]] ||
   [[ $# -gt 2 || ( -n "${2:-}" && "$2" != --apply ) ]]; then
  log_error "Expected an explicit Linnex app or GPU image with a release tag and optional --apply"
  exit 2
fi
registry=${BASH_REMATCH[1]}
repo=${BASH_REMATCH[2]}
tag=${BASH_REMATCH[4]}
if [[ "$registry" == ghcr.io/zamb124 ]]; then
  digest=$(gh api "users/zamb124/packages/container/$repo/versions?per_page=100" --paginate \
    --jq ".[] | select(.metadata.container.tags | index(\"$tag\")) | .name")
else
  digest=$(bash "$(dirname "$0")/cloudru_manifest_digest.sh" "$repo" "$tag")
fi
[[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]] || { log_error "Cannot verify $ref"; exit 1; }

ssh -o BatchMode=yes -o StrictHostKeyChecking=yes -o ConnectTimeout=15 "${SSH_USER}@${MASTER_HOST_IP}" \
  bash -s -- "$ref" "$digest" "${2:-preview}" <<'REMOTE'
set -euo pipefail
[[ $(hostname -s) == master ]]
exec 9>/run/lock/linnex-build-space.lock
flock -n 9
df -h /
unset DOCKER_CONTEXT BUILDX_BUILDER
export DOCKER_HOST=unix:///var/run/docker.sock
docker system df
containers=$(docker ps -aq)
[[ -z "$containers" ]] || { echo "Host Docker containers present"; exit 1; }
if pgrep -x docker-buildx >/dev/null; then echo "Builder busy"; exit 1; fi
id=$(docker image ls --no-trunc --format '{{.ID}}' "$1")
if [[ -n "$id" ]]; then
  [[ "$id" == "$2" ]] || { echo "Unexpected image $1"; exit 1; }
  echo "Matched $1 $id"
else
  echo "Already absent: $1"
fi
[[ "$3" == --apply ]] || exit 0
if [[ -n "$id" ]]; then docker image rm "$1"; fi
# BuildKit excludes active references. Keep recently used layers too.
docker buildx prune --builder default --force --filter until=5m | tail -1
docker system df
df -h /
REMOTE
