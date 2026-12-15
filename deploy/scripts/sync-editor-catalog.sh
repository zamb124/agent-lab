#!/usr/bin/env bash
# Проверяет каталог внутри образа, применяет только по явному --apply.
# Передать ревизии, из которых ранее устанавливали штатные настройки.
set -euo pipefail
source "$(dirname "$0")/_common.sh"
mode=check
if [[ ${1:-} == --apply ]]; then mode=apply; shift; fi
[[ $# -gt 0 ]] || { echo "Укажите исходные git-ревизии каталога" >&2; exit 2; }
cd "$(dirname "$0")/../.."
{
  index=0
  for rev in "$@"; do
    git archive --format=tar --prefix="$index/" "$(git rev-parse --verify "$rev^{commit}")" -- \
      apps/flows/bundles/lara/{flow.json,prompts} \
      apps/flows/bundles/_seed/agent_skills/{code-node,flows-node-edit}
    index=$((index + 1))
  done
} | gzip | $KUBECTL -n "$PLATFORM_NS" exec -i deployment/flows -- python -c "$(cat deploy/scripts/editor_catalog.py)" "$mode" "$#"
