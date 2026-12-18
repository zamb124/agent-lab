#!/usr/bin/env bash
# Построение индекса до транзакционной миграции на заполненном кластере.
source "$(dirname "$0")/_common.sh"
set -euo pipefail
require_command kubectl
require_command python3
cd "$(dirname "$0")/../.."
index="${1:-hnsw}"
case "$index" in
    hnsw) migration=0004_runet_cosine_hnsw ;;
    lexical) migration=0005_weighted_lexical_search ;;
    *) echo "Usage: $0 [hnsw|lexical]" >&2; exit 2 ;;
esac
log_section "RAG — $index"
# Один процесс. У postgres-0 /dev/shm ограничен, параллельный HNSW там не помещается.
python3 - "$migration" <<'PY' | kubectl -n "${PLATFORM_NS:-platform}" exec -i postgres-0 -- psql -X -v ON_ERROR_STOP=1 -U platform_user -d platform_rag
import runpy
import sys

sql = runpy.run_path(f"migrations/rag/{sys.argv[1]}.py")["INDEX_SQL"].strip()
prefix = "CREATE INDEX IF NOT EXISTS "
if not sql.strip().startswith(prefix):
    raise ValueError("Expected a single idempotent CREATE INDEX")
index = sql[len(prefix):].split()[0]
print("SET max_parallel_maintenance_workers = 0;")
print("SET maintenance_work_mem = '3200MB';")
print(sql.replace(prefix, "CREATE INDEX CONCURRENTLY IF NOT EXISTS ", 1) + ";")
print(f"""
DO $check$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_index WHERE indexrelid = '{index}'::regclass
        AND indisvalid AND indisready
    ) THEN
        RAISE EXCEPTION 'Invalid {index} index, inspect pg_index before retrying';
    END IF;
END $check$;
""")
PY
log_ok "Индекс готов"
