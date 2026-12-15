#!/usr/bin/env bash
# Read-only release preflight. Export counts and hashes, never source, graph bodies or credentials.
set -euo pipefail
source "$(dirname "$0")/_common.sh"
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
query() {
  $KUBECTL -n "$PLATFORM_NS" exec -i postgres-0 -- env PGOPTIONS='-c default_transaction_read_only=on -c statement_timeout=30000' psql -XAtq -v ON_ERROR_STOP=1 -U platform_user -d "$1"
}
query platform_shared > "$scratch/slots" <<'SQL'
SELECT json_build_array(md5(jsonb_build_array(company_id,flow_id,node_id)::text),
  md5(catalog_id),ARRAY(SELECT md5(p.program_id) FROM sandbox_programs p WHERE p.company_id=g.company_id AND p.manifest_digest=g.image_digest),to_jsonb(g)->>'branch_id')
FROM sandbox_guests g;
SQL
query platform_agents > "$scratch/refs" <<'SQL'
WITH graphs AS (
  SELECT company_id,flow_id,'default' AS branch,nodes::jsonb AS nodes FROM flows WHERE is_current
  UNION ALL
  SELECT company_id,flow_id,b.key,b.value->'nodes' FROM flows
    CROSS JOIN LATERAL jsonb_each(CASE WHEN jsonb_typeof(branches::jsonb)='object' THEN branches::jsonb ELSE '{}' END) b
    WHERE is_current
)
SELECT json_build_array(md5(jsonb_build_array(company_id,flow_id,n.key)::text),
  md5(n.value->>'catalog_id'),md5(n.value->>'program_id'),branch)
FROM graphs CROSS JOIN LATERAL jsonb_each(CASE WHEN jsonb_typeof(nodes)='object' THEN nodes ELSE '{}' END) n
WHERE n.value->>'node_type'='code_agent' OR n.value ? 'program_id' AND n.value ? 'catalog_id';
SQL
python3 - "$scratch" <<'PY'
import json
import sys
from pathlib import Path
root = Path(sys.argv[1])
slots, refs = ([json.loads(line) for line in (root / file).read_text().splitlines()] for file in ("slots", "refs"))
issues = 0
for key, catalog, programs, branch in slots:
    matches = [ref for ref in refs if ref[:2] == [key, catalog] and ref[2] in programs]
    if len(matches) != 1 or matches[0][3] != (branch or "default"):
        issues += 1
unbound = sum(bool(catalog or program) and not any(slot[:2] == [key, catalog] and program in slot[2] and (slot[3] or 'default') == branch for slot in slots) for key, catalog, program, branch in refs)
print(f"slots={len(slots)} nodes={len(refs)} named={sum(row[3] != 'default' for row in refs)} ambiguous={issues} unbound={unbound}")
if issues or unbound:
    raise SystemExit("Review project ownership before rollout")
PY
