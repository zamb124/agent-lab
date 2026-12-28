#!/usr/bin/env bash
# Сверить снимки с бандлом работающего frontend. Обновить только выбранные пути:
# bash deploy/scripts/check-seo-snapshots.sh --apply / /about
set -euo pipefail
# shellcheck source=deploy/scripts/_common.sh
source "$(dirname "$0")/_common.sh"
cd "$(dirname "$0")/../.."
$KUBECTL -n "$PLATFORM_NS" rollout status deployment/frontend --timeout=90s
$KUBECTL -n "$PLATFORM_NS" exec -i deployment/frontend -c frontend -- \
  python - "$@" < deploy/scripts/seo_snapshots.py
