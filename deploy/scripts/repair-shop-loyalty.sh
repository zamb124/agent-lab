#!/usr/bin/env bash
# Apply only Shop 0026 before the next image rollout. No changes to the running image.
set -e
# shellcheck source=deploy/scripts/_common.sh
source "$(dirname "$0")/_common.sh"
cd "$(dirname "$0")/../.."

namespace="${PLATFORM_NS:-platform}"
migration=migrations/shop/0026_loyalty_reward_kind.py
shop_query() {
  kubectl -n "$namespace" exec postgres-0 -- psql -XqAt -v ON_ERROR_STOP=1 \
    -U platform_user -d platform_shop -c "BEGIN READ ONLY; $1; ROLLBACK;"
}

repaired() {
  [[ "$(shop_query "SELECT EXISTS (SELECT FROM oxyde_migrations WHERE name='0026_loyalty_reward_kind')
    AND EXISTS (SELECT FROM information_schema.columns WHERE table_schema='public'
      AND table_name='shop_loyalty_programs' AND column_name='reward_kind'
      AND udt_name='shop_loyalty_reward_kind_enum' AND is_nullable='NO'
      AND column_default LIKE '%discount_minor%')")" == t ]]
}

apply_repair() {
  local applied
  applied=$(shop_query "SELECT name FROM oxyde_migrations ORDER BY name") || return 1
  [[ $(echo "$applied" | wc -l) -eq 25 && "${applied##*$'\n'}" == 0025_order_terms ]] || return 1
  [[ "$(shop_query 'SELECT count(*) FROM shop_loyalty_programs')" == 0 ]] || return 1
  # Expand variables in the pod.
  # shellcheck disable=SC2016
  kubectl -n "$namespace" exec -i deploy/shop -c shop -- sh -ec '
    shipped=$(for path in migrations/shop/*.py; do basename "$path" .py; done | sort)
    test "$shipped" = "$1"
    root=$(mktemp -d)
    trap '\''rm -rf "$root"'\'' EXIT
    mkdir -p "$root/migrations/shop"
    cp migrations/shop/*.py "$root/migrations/shop/"
    cp migrations/services.json "$root/migrations/"
    ln -s "$PWD/conf.json" "$root/conf.json"
    cat > "$root/migrations/shop/0026_loyalty_reward_kind.py"
    AGENT_LAB_PROJECT_ROOT="$root" python -m scripts.db.migrate upgrade --service shop
  ' sh "$applied" < "$migration"
}

refresh_worker() {
  local ip state
  ip=$(kubectl -n "$namespace" get pods -l app=shop-worker -o jsonpath='{.items[*].status.podIP}')
  [[ "$ip" =~ ^[0-9.]+$ ]] || return 1
  state=$(shop_query "SELECT CASE
    WHEN count(*) FILTER (WHERE state IS DISTINCT FROM 'idle' OR xact_start IS NOT NULL)>0 THEN 'busy'
    WHEN count(*) FILTER (WHERE backend_start < (SELECT applied_at AT TIME ZONE 'UTC'
      FROM oxyde_migrations WHERE name='0026_loyalty_reward_kind'))>0 THEN 'stale'
    ELSE 'fresh' END FROM pg_stat_activity WHERE datname=current_database() AND client_addr='$ip'::inet")
  case "$state" in
    fresh) log_skip "Shop worker connections" ;;
    stale) kubectl -n "$namespace" rollout restart deployment/shop-worker ;;
    *) log_error "Shop worker not idle"; return 1 ;;
  esac
  kubectl -n "$namespace" rollout status deployment/shop-worker --timeout=300s
}

case "${1:---check}" in
  --apply) idempotent "Shop 0026" repaired apply_repair ;;
  --refresh-worker) check_step "Shop 0026 applied" repaired; refresh_worker ;;
  --check) ;;
  *) log_error "Usage: $0 [--check|--apply|--refresh-worker]"; exit 2 ;;
esac
check_step "Shop reward_kind schema and migration receipt" repaired
