#!/usr/bin/env bash
# shellcheck source=deploy/scripts/_common.sh
source "$(dirname "$0")/_common.sh"
set -euo pipefail

require_command ssh
keep="${GPU_PRUNE_KEEP_TAGS:-3}"
apply="${APPLY:-0}"
if ! [[ "$keep" =~ ^[1-9][0-9]*$ && "$apply" =~ ^[01]$ ]]; then
  log_error "Нужны GPU_PRUNE_KEEP_TAGS >= 1 и APPLY=0 или 1"
  exit 2
fi
log_section "Кэш релизов на master (оставить $keep последних тегов каждого образа и используемые образы)"
ssh -o BatchMode=yes -o ConnectTimeout=10 "${GPU_SSH:-${SSH_USER}@${MASTER_HOST_IP}}" \
  "python3 - $keep $apply" <"$(dirname "$0")/release_cache.py"
