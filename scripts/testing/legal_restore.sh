#!/usr/bin/env bash
# Requires the local test stack with accepted workspaces. Never connects to a configured service URL.
set -euo pipefail

root=$(cd "$(dirname "$0")/../.." && pwd)
container=agentlab_postgres_test
temp_db="proof_$(date +%s)_$$_$RANDOM"
source_db=platform_shared
test_pg() {
    docker exec -i "$container" "$@"
}
psql_test() {
    test_pg psql -XqAt -v ON_ERROR_STOP=1 -U platform_user -d "$@"
}
verify() {
    psql_test "$@" < "$root/deploy/scripts/legal-journal.sql"
}

# The source is read-only throughout. Limit the dump to the journal. Trigger functions
# are not dependencies included by pg_dump --table, so copy the function separately.
reference=$(verify "$source_db" -v checkpoint=1)
echo "$reference"
sha=${reference##*sha256=}
[[ "$sha" =~ ^[0-9a-f]{64}$ ]]
test_pg createdb -U platform_user -T template0 "$temp_db"
trap 'test_pg dropdb -U platform_user "$temp_db"' EXIT
psql_test "$source_db" -c "SELECT pg_get_functiondef('public.legal_records_guard()'::regprocedure)" | psql_test "$temp_db"
test_pg pg_dump -U platform_user --no-owner --no-acl --table=public.legal_records --format=custom "$source_db" |
    test_pg pg_restore -U platform_user --exit-on-error --single-transaction --dbname="$temp_db"
verify "$temp_db" -v reference="$sha"
expect_rejection() {
    if verify "$temp_db" -v reference="$1" >/dev/null 2>&1; then
        echo "Expected journal rejection: $2" >&2
        exit 1
    fi
    echo "Rejected $2"
}
expect_rejection "$(printf '%064d' 0)" "wrong reference"
if psql_test "$temp_db" -c 'DELETE FROM public.legal_records WHERE FALSE' >/dev/null 2>&1; then
    echo "Restored journal is writable" >&2
    exit 1
fi
echo "Rejected rewrite"
# Deliberately damage only this process's disposable copy.
psql_test "$temp_db" -c 'ALTER TABLE public.legal_records DISABLE TRIGGER legal_records_no_rewrite'
expect_rejection "$sha" "disabled trigger"
psql_test "$temp_db" -c 'DELETE FROM public.legal_records WHERE record_id = (SELECT min(record_id) FROM public.legal_records);
    ALTER TABLE public.legal_records ENABLE TRIGGER legal_records_no_rewrite'
expect_rejection "$sha" "missing record"
psql_test "$temp_db" -c "ALTER TABLE public.legal_records DISABLE TRIGGER legal_records_no_rewrite;
    UPDATE public.legal_records SET body = body || ' ' WHERE record_id = (SELECT max(record_id) FROM public.legal_records);
    ALTER TABLE public.legal_records ENABLE TRIGGER legal_records_no_rewrite"
if verify "$temp_db" -v checkpoint=1 >/dev/null 2>&1; then
    echo "Damaged journal passed as a new checkpoint" >&2
    exit 1
fi
echo "Rejected corrupt document"
