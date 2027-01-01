#!/usr/bin/env bash
# Проверка сохранённых графов Lara в текущих компаниях. Вывод только агрегатов.
set -euo pipefail
source "$(dirname "$0")/_common.sh"
$KUBECTL -n "$PLATFORM_NS" exec -i postgres-0 -- env PGOPTIONS='-c default_transaction_read_only=on -c statement_timeout=30000' psql -XAtq -v ON_ERROR_STOP=1 -U platform_user -d platform_agents <<'SQL'
SELECT source, count(*),
 count(*) FILTER (WHERE branches::jsonb ? 'stock'),
 count(*) FILTER (WHERE branches::jsonb ? 'networkle'),
 count(*) FILTER (WHERE nodes::jsonb #> '{main,agent_skills}' ? 'business-services'),
 count(*) FILTER (WHERE branches::jsonb ? 'node_helper'),
 count(*) FILTER (WHERE branches::jsonb #> '{code_helper,nodes,main,react,initial_agent_skills}' IS NOT NULL)
FROM flows WHERE is_current AND flow_id='lara' GROUP BY source;
SELECT agent_skill_id, count(*), encode(sha256(convert_to(btrim(body_markdown),'UTF8')),'hex')
FROM agent_skills WHERE agent_skill_id IN ('warehouse-operations','business-services','flows-code','code-node','flows-node-edit','flows-editor','flows-platform','llm-node-config') GROUP BY 1,3;
SELECT key, count(*), encode(sha256(convert_to(btrim(value#>>'{nodes,main,prompt}'),'UTF8')),'hex')
FROM flows, jsonb_each(branches::jsonb) WHERE is_current AND flow_id='lara' AND (key IN ('flows','stock','networkle') OR right(key, 7) = '_helper') GROUP BY 1,3;
SQL
