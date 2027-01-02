#!/usr/bin/env bash
# Physical restore rehearsal. No live DSN, test stack volume or production credentials are accepted.
set -euo pipefail
cd "$(dirname "$0")/../.."
work=$(mktemp -d)
node=
replica=
network=
discard_node() {
    if [[ -n "$node" ]]; then
        docker rm -f -v "$node" >/dev/null
        node=
    fi
}
cleanup() {
    if [[ -n "$replica" ]]; then docker rm -f -v "$replica" >/dev/null; fi
    discard_node
    if [[ -n "$network" ]]; then docker network rm "$network" >/dev/null; fi
    rm -rf "$work"
}
trap cleanup EXIT
network=$(docker network create "payment-dr-$(openssl rand -hex 8)")
export POSTGRES_PASSWORD
POSTGRES_PASSWORD=$(openssl rand -hex 24)
launch() {
    node=$(docker run --platform linux/amd64 --pull never -d --init --network "$network" --publish 127.0.0.1::5432 \
        --env POSTGRES_USER=platform_user --env POSTGRES_PASSWORD --env POSTGRES_DB=platform_shared \
        --entrypoint bash agentlab-postgres:local -ec "$1")
}
sql() {
    docker exec -i -e PGPASSWORD="$POSTGRES_PASSWORD" "$node" psql -XqAt -v ON_ERROR_STOP=1 -U platform_user -d platform_shared "$@"
}
ready() {
    for ((attempt=0;attempt<180;attempt++)); do
        if [[ $(sql -h 127.0.0.1 -c 'SELECT NOT pg_is_in_recovery()' 2>/dev/null || true) == t ]]; then
            return
        fi
        sleep 0.5
    done
    docker logs --tail 12 "$node" >&2
    exit 1
}
migrate() {
    local address
    address=$(docker port "$node" 5432/tcp)
    [[ "$address" =~ ^127\.0\.0\.1:[0-9]+$ ]]
    uv run python - "$address" "$1" "$2" <<'PY'
import asyncio
import os
import sys
from oxyde import db
from oxyde.migrations import apply_migrations

async def run():
    url = f"postgresql://platform_user:{os.environ['POSTGRES_PASSWORD']}@{sys.argv[1]}/platform_shared"
    await db.init(shared=url)
    try:
        applied = await apply_migrations(sys.argv[2], db_alias="shared")
        if sys.argv[3] == "repeat" and applied:
            raise RuntimeError(f"Unexpected migrations: {applied}")
        print(f"Applied migrations: {len(applied)}")
    finally:
        await db.close()

asyncio.run(run())
PY
}
audit() {
    local address
    address=$(docker port "$node" 5432/tcp)
    [[ "$address" =~ ^127\.0\.0\.1:[0-9]+$ ]]
    uv run python - "$address" "$1" <<'PY'
import asyncio
import os
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from oxyde import atomic, db, execute_raw
from core.models.payment_transaction import PaymentTransaction
from core.models.identity_models import Company
from core.models.balance_entry import BalanceEntry

async def run():
    url = f"postgresql://platform_user:{os.environ['POSTGRES_PASSWORD']}@{sys.argv[1]}/platform_shared"
    await db.init(shared=url)
    try:
        problems = await BalanceEntry.discrepancies_by_company_id_asc()
        if sys.argv[2] == "router_seed":
            from scripts.testing.router_restore import seed
            await seed()
        elif sys.argv[2] == "router_verify":
            from scripts.testing.router_restore import verify
            await verify()
        elif sys.argv[2] == "poster":
            from scripts.testing.payment_role_probe import exercise
            await exercise()
        elif sys.argv[2] == "historical_refund":
            assert not problems, problems
            order = await PaymentTransaction.by_transaction_id("probe:old")
            assert order and order.external_payment_id == "311"
            try:
                async with atomic(using="shared"):
                    await execute_raw("SET LOCAL ROLE payment_poster", [], using="shared")
                    assert await PaymentTransaction.apply_return(order, full=True, reported_kopecks=2001)
                    await execute_raw("SET CONSTRAINTS ALL IMMEDIATE", [], using="shared")
                    now = datetime.now(UTC)
                    rows = await BalanceEntry.acquiring_movements("demo", now-timedelta(days=1), now+timedelta(days=1))
                    original, = [r for r in rows if r.order == "probe:old" and r.historical]
                    reversal, = [r for r in rows if r.order == "probe:old" and not r.historical]
                    assert original.kopecks == 2001 and original.issue == "historical_review"
                    assert reversal.kopecks == -2001 and not reversal.issue
                    assert not await BalanceEntry.discrepancies_by_company_id_asc()
                    raise ConnectionAbortedError("roll back trial")
            except ConnectionAbortedError as exc:
                assert str(exc) == "roll back trial"
        elif sys.argv[2] == "ok":
            assert not problems, problems
            company = await Company.get("probe")
            assert company and company.balance == Decimal("150.01000000000001")
            history = await BalanceEntry.for_company_by_position_asc("probe")
            now = datetime.now(UTC)
            rows = await BalanceEntry.acquiring_movements("demo", now-timedelta(days=1), now+timedelta(days=1))
            old = [row for row in rows if row.order == "probe:old"]
            assert len(old) == 1 and old[0].historical and old[0].kopecks == 2001 and not old[0].issue
            assert [row.delta for row in history] == [Decimal("50.00000000000001"), Decimal("100.01")]
        else:
            assert problems.get("probe", 0) > 0, problems
        print("Checked:", sys.argv[2])
    finally:
        await db.close()

asyncio.run(run())
PY
}
launch 'install -d -o postgres -g postgres /tmp/archive
    exec docker-entrypoint.sh postgres -c archive_mode=on -c "archive_command=cp %p /tmp/archive/%f"'
# Use the private socket for SQL, and localhost authentication for the disposable migration pool.
ready
mkdir "$work/initial"
for file in migrations/shared/[0-9]*.py; do
    name=${file##*/}
    if ((10#${name%%_*} < 66)); then cp "$file" "$work/initial/"; fi
done
migrate "$work/initial" initial
sql <<'SQL'
INSERT INTO companies(company_id,name,members,metadata,billing_period_start,created_at,updated_at,balance,current_month_spent)
VALUES ('probe','synthetic','{}','{}',date_trunc('month',now()),now(),now(),50.00000000000001,0.00005);
INSERT INTO payment_transactions(transaction_id,company_id,user_id,amount,payment_provider,created_at,metadata,
                                  external_payment_id,status,balance_applied,completed_at)
VALUES ('probe:old','probe','operator',20.01,'tinkoff',now(),'{"provider":"demo"}','311','success',true,now());
INSERT INTO external_payment_claims (claim_id,payment_provider,external_payment_id,transaction_id)
VALUES ('tinkoff:311','tinkoff','311','probe:old');
SQL
preflight() {
    local result
    result=$(sql <scripts/db/payment_preflight.sql)
    if [[ "$result" != "$1" ]]; then
        printf 'Unexpected preflight counts: %s\n' "$result" >&2
        exit 1
    fi
}
preflight ''
sql -c "UPDATE payment_transactions SET amount=0.001 WHERE transaction_id='probe:old'"
preflight 'invalid_payment_amount|1'
sql -c "UPDATE payment_transactions SET amount=20.01 WHERE transaction_id='probe:old'"
preflight ''
migrate migrations/shared upgrade
migrate migrations/shared repeat
[[ $(sql -c "SELECT count(*) FROM balance_entries WHERE position=0 AND balance_after=50.00000000000001 AND spent_after=0.00005") == 1 ]]
sql < scripts/testing/payment_roles.sql
sql -c 'CREATE ROLE router_restore_receipts NOLOGIN'
sql -v receipt_role=router_restore_receipts < deploy/scripts/router_receipts.sql
sql < scripts/db/payment_readiness.sql
docker exec -u postgres "$node" pg_basebackup -U platform_user -c fast -X stream -D /tmp/base
docker exec -u postgres "$node" pg_verifybackup /tmp/base
# Both recovery paths must contain the same transaction. Use a second Postgres
# container and a separate data volume, never a socket, password or DSN from the host.
primary=$node
docker exec -u postgres "$primary" bash -ec 'echo "host replication platform_user samenet scram-sha-256" >> "$PGDATA/pg_hba.conf"'
sql -c 'SELECT pg_reload_conf()'
host=$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$primary")
[[ "$host" =~ ^[0-9.]+$ ]]
# shellcheck disable=SC2016 # Expanded inside the replica, never on the host.
launch 'while [ ! -e /tmp/replica-ready ]; do sleep 0.1; done
    export PGPASSWORD="$POSTGRES_PASSWORD"
    exec docker-entrypoint.sh postgres -c archive_mode=off'
replica=$node
node=$primary
docker exec -e SOURCE="$host" "$replica" bash -ec '
    install -d -m 0700 -o postgres -g postgres "$PGDATA"
    export PGPASSWORD="$POSTGRES_PASSWORD"
    gosu postgres pg_basebackup -d "host=$SOURCE user=platform_user application_name=payment_standby" \
        -R -D "$PGDATA" -c fast -X stream -w
    touch /tmp/replica-ready'
sql -c "ALTER SYSTEM SET synchronous_standby_names='FIRST 1 (payment_standby)'"
sql -c 'SELECT pg_reload_conf()'
sync_ready="SELECT count(*) FROM pg_stat_replication WHERE application_name='payment_standby' AND state='streaming' AND sync_state='sync'"
for ((attempt=0;attempt<90;attempt++)); do
    if [[ $(sql -c "$sync_ready") == 1 ]]; then break; fi
    sleep 1
done
[[ $(sql -c "$sync_ready") == 1 ]]
[[ $(sql -c 'SHOW synchronous_commit') == on ]]
# The new payment exists only in WAL, outside the base backup.
sql <<'SQL'
BEGIN;
SET LOCAL ROLE payment_poster;
SET LOCAL statement_timeout = '15s';
INSERT INTO payment_transactions(transaction_id,company_id,user_id,amount,payment_provider,created_at,metadata,
                                  external_payment_id,status,balance_applied,completed_at)
VALUES ('probe:card','probe','payer',100.01,'tinkoff',now(),'{}','112233','success',true,now());
INSERT INTO external_payment_claims (claim_id,payment_provider,external_payment_id,transaction_id)
VALUES ('tinkoff:112233','tinkoff','112233','probe:card');
INSERT INTO balance_entries
    (entry_id,company_id,position,kind,reference,actor_id,delta,balance_after,spent_after,period_start,created_at)
SELECT gen_random_uuid()::text,company_id,1,'tinkoff','probe:card','payer',100.01,
       balance+100.01,current_month_spent,billing_period_start,now()
FROM companies;
COMMIT;
SQL
audit router_seed
sql -c "SELECT pg_create_restore_point('after_card')"
audit ok
segment=$(sql -c 'SELECT pg_walfile_name(pg_switch_wal())')
for ((attempt=0;attempt<90;attempt++)); do
    if [[ $(sql -c "SELECT last_archived_wal >= '$segment' FROM pg_stat_archiver") == t ]]; then break; fi
    sleep 1
done
[[ $(sql -c "SELECT last_archived_wal >= '$segment' FROM pg_stat_archiver") == t ]]
docker exec "$node" tar -C /tmp -cf - base archive >"$work/physical.tar"
# Fence the original writer before promotion, then independently rehearse PITR.
discard_node
node=$replica
replica=
start=$SECONDS
[[ $(sql -c 'SELECT pg_is_in_recovery()') == t ]]
[[ $(sql -c 'SELECT pg_promote(true,30)') == t ]]
ready
audit router_verify
audit ok
preflight ''
[[ $(sql -c "SELECT count(*) FROM external_payment_claims WHERE transaction_id='probe:card'") == 1 ]]
sql -c 'BEGIN; CREATE TEMP TABLE write_check(i int); INSERT INTO write_check VALUES(1); COMMIT'
echo "Synchronous failover verified in $((SECONDS-start))s; missing credits: 0."
discard_node
start=$SECONDS
launch 'while [ ! -e /tmp/restore-ready ]; do sleep 0.1; done
    exec docker-entrypoint.sh postgres -c "restore_command=cp /tmp/archive/%f %p" \
      -c recovery_target_name=after_card -c recovery_target_action=promote'
docker exec -i "$node" bash -ec '
    tar -C /tmp -xf -
    mkdir -p "$PGDATA"
    cp -a /tmp/base/. "$PGDATA/"
    touch "$PGDATA/recovery.signal"
    chown -R postgres:postgres "$PGDATA" /tmp/archive
    chmod 0700 "$PGDATA"
    touch /tmp/restore-ready
' <"$work/physical.tar"
ready
elapsed=$((SECONDS-start))
migrate migrations/shared repeat
audit router_verify
[[ $(sql -c "SELECT count(*) FROM companies WHERE balance=150.01000000000001 AND balance_version=1") == 1 ]]
[[ $(sql -c 'SELECT count(*) FROM balance_postings HAVING SUM(amount)=0') == 10 ]]
[[ $(sql -c "SELECT count(*) FROM external_payment_claims WHERE transaction_id='probe:card'") == 1 ]]
preflight ''
audit ok
expect_rejection() {
    local expected="$1" statement="$2"
    if sql -c "$statement" >"$work/rejected" 2>&1 || ! grep -Fq "$expected" "$work/rejected"; then
        echo "Expected specific rejection: $expected" >&2
        cat "$work/rejected" >&2
        exit 1
    fi
}
[[ $(sql -c 'SET ROLE payment_reader; SELECT count(*) FROM balance_postings') == 10 ]]
expect_rejection 'permission denied' 'SET ROLE payment_reader; SELECT * FROM payment_transactions'
expect_rejection 'permission denied' 'SET ROLE payment_reader; DELETE FROM balance_entries'
expect_rejection 'permission denied' 'SET ROLE payment_poster; DELETE FROM balance_entries'
expect_rejection 'permission denied' 'SET ROLE payment_poster; UPDATE companies SET balance=1000'
expect_rejection 'permission denied' 'SET ROLE payment_poster; UPDATE payment_transactions SET amount=1000'
expect_rejection 'permission denied' 'SET ROLE payment_poster; UPDATE payment_notifications SET raw_data=NULL'
expect_rejection 'permission denied' 'SET ROLE payment_poster; UPDATE usage SET cost=0'
expect_rejection 'permission denied' 'SET ROLE payment_poster; UPDATE external_payment_claims SET transaction_id=transaction_id'
expect_rejection 'permission denied' 'SET ROLE payment_poster; TRUNCATE balance_entries'
expect_rejection 'must be owner' 'SET ROLE payment_poster; ALTER TABLE balance_entries DISABLE TRIGGER billing_immutable'
expect_rejection 'Balance update requires a matching ledger entry' 'UPDATE companies SET balance=0'
expect_rejection 'Financial history is append-only' 'DELETE FROM external_payment_claims'
expect_rejection 'Cannot remove a settled payment' 'DELETE FROM payment_transactions'
expect_rejection 'Cannot change a settled payment' 'UPDATE payment_transactions SET amount=5'
expect_rejection 'Missing payment ledger entry' "UPDATE payment_transactions SET status='refunded' WHERE transaction_id='probe:card'"
expect_rejection 'Financial history is append-only' "UPDATE external_payment_claims SET transaction_id='other'"
expect_rejection 'Financial history is append-only' 'DELETE FROM balance_entries'
expect_rejection 'duplicate key' 'INSERT INTO balance_entries SELECT * FROM balance_entries'
expect_rejection 'duplicate key' 'INSERT INTO external_payment_claims SELECT * FROM external_payment_claims'
sql <<'SQL'
BEGIN;
INSERT INTO payment_transactions(transaction_id,company_id,user_id,amount,payment_provider,created_at,metadata,
                                  external_payment_id,status,balance_applied,completed_at)
VALUES ('probe:early','probe','payer',12.34,'tinkoff',now(),'{}','224466','refunded',false,now());
INSERT INTO external_payment_claims (claim_id,payment_provider,external_payment_id,transaction_id)
VALUES ('tinkoff:224466','tinkoff','224466','probe:early');
COMMIT;
SQL
expect_rejection 'Cannot change a settled payment' "UPDATE payment_transactions SET external_payment_id='other' WHERE transaction_id='probe:early'"
expect_rejection 'Invalid state for a settled payment' "UPDATE payment_transactions SET status='pending' WHERE transaction_id='probe:early'"
audit ok
# The restored poster can reverse only a backed credit. Roll back the trial as a unit.
sql <<'SQL'
BEGIN;
SET LOCAL ROLE payment_poster;
UPDATE payment_transactions SET status='refunded' WHERE transaction_id='probe:card';
INSERT INTO balance_entries
    (entry_id,company_id,position,kind,reference,actor_id,delta,balance_after,spent_after,period_start,created_at)
SELECT gen_random_uuid()::text,company_id,2,'refund','probe:card','bank',-100.01,
       balance-100.01,current_month_spent,billing_period_start,now()
FROM companies WHERE company_id='probe';
SET CONSTRAINTS ALL IMMEDIATE;
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM companies WHERE balance=50.00000000000001 AND balance_version=2)
    THEN RAISE EXCEPTION 'Refund not projected'; END IF;
END $$;
ROLLBACK;
SQL
audit ok
echo "Restricted posting, reversal, read-only audit and forbidden writes verified."
audit historical_refund
audit poster
audit ok
if [[ "${PAYMENT_RESTORE_LOAD:-0}" == 1 ]]; then
    address=$(docker port "$node" 5432/tcp)
    [[ "$address" =~ ^127\.0\.0\.1:[0-9]+$ ]]
    uv run python -m scripts.testing.payment_backlog "$address" | awk '!/payments.balance_updated/ {print; fflush()}'
fi
# Negative controls are run exclusively on the disposable replacement.
sql -c "ALTER TABLE external_payment_claims DISABLE TRIGGER claim_immutable;
    DELETE FROM external_payment_claims WHERE transaction_id='probe:card';
    ALTER TABLE external_payment_claims ENABLE TRIGGER claim_immutable"
audit missing_claim
preflight 'missing_bank_claim|1'
sql -c "INSERT INTO external_payment_claims(claim_id,payment_provider,external_payment_id,transaction_id)
    VALUES ('tinkoff:112233','tinkoff','112233','probe:card');
    ALTER TABLE companies DISABLE TRIGGER billing_guard;
    UPDATE companies SET balance=balance-0.01 WHERE company_id='probe';
    ALTER TABLE companies ENABLE TRIGGER billing_guard"
audit wrong_projection
echo "Physical restore passed. Replacement ready in ${elapsed}s, missing committed payments at archive point: 0."
