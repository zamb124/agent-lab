#!/usr/bin/env bash
# Exercise the offline rename twice against disposable copies in a private
# Unix-socket-only server. The source connection is used exclusively by pg_dump.
source "$(dirname "$0")/_common.sh"
set -euo pipefail

previous="${PREVIOUS_SERVICE:?set the current service name}"
[[ "$previous" =~ ^[a-z][a-z0-9_]{1,28}$ && "$previous" != networkle ]] || exit 2
sql="$(dirname "$0")/../../scripts/db/networkle_cutover.sql"
test -s "$sql"
log_do "Rehearse NetWorkle upgrade on isolated PostgreSQL copies"
$KUBECTL -n "$PLATFORM_NS" exec -i postgres-0 -- gosu postgres bash -ceu '
set -o pipefail
umask 077
work=$(mktemp -d)
cleanup() {
  if [ -e "$work/data/postmaster.pid" ]; then
    pg_ctl -D "$work/data" -m fast -w stop >/dev/null || return 1
  fi
  rm -rf -- "$work"
}
trap cleanup EXIT
cat > "$work/upgrade.sql"
initdb -D "$work/data" -U platform_user --auth-local=trust --auth-host=reject --no-sync > /dev/null
pg_ctl -D "$work/data" -o "-c listen_addresses= -k $work -p 35432 -c shared_buffers=32MB" -l "$work/pg.log" -w start >/dev/null
copy_psql() {
  psql -X -h "$work" -p 35432 -v ON_ERROR_STOP=1 -U platform_user "$@"
}
for db in "platform_$1" platform_shared platform_wiki platform_worktracker; do
  pg_dump -U platform_user --no-owner --no-acl -C -d "$db" | copy_psql -d postgres -q > /dev/null
  echo "$db copied"
done
before=$(copy_psql -At -d "platform_$1" -c "SELECT count(*) FROM ${1}_entities")
for pass in 1 2; do
  copy_psql -d postgres -v previous_service="$1" -q -f "$work/upgrade.sql" >/dev/null
  after=$(copy_psql -At -d platform_networkle -c "SELECT count(*) FROM networkle_entities")
  test "$before" = "$after"
  echo "pass=$pass entities=$after"
done
copy_psql -d platform_networkle -q -c "CREATE UNIQUE INDEX ON namespace_templates(company_id,template_id); CREATE UNIQUE INDEX ON namespace_template_types(template_key,type_id);"
' bash "$previous" < "$sql"
log_ok "NetWorkle rehearsal completed"
