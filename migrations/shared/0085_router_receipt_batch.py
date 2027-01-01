"""Lease and read the authorized settlement inputs in one row lock, before any network call."""

from oxyde.migrations import MigrationContext

depends_on = "0084_router_managed_receipt"

_COLUMNS = "operation_id text, body text, proof text, attempt bigint, last_attempt boolean"
_RETURN = "o.operation_id::text, o.pending_receipt, o.receipt_proof, o.receipt_attempts, o.receipt_retry_at IS NULL"
_BATCH = "public.router_claim_batch(boolean)"


def _lease(ctx: MigrationContext, *, scoped: bool) -> None:
    name = "router_claim_batch(only_published boolean)" if scoped else "router_claim_receipts()"
    columns = _COLUMNS
    fields = _RETURN
    scope = ""
    if scoped:
        columns += ", method text, binding text, pricing text"
        scope = "AND (NOT only_published OR o.network_path->>'settlement_digest' IS NOT NULL)"
        fields += """,
            o.endpoint::text, o.network_path->>'settlement_digest',
            CASE WHEN o.cost_origin='platform'
                   AND (o.reservation_id=o.operation_id OR o.tariff->>'source'='platform_free')
                   AND o.network_path->>'settlement_digest' IS NOT NULL
                 THEN jsonb_build_object('held', o.held_rub::text, 'tariff', o.tariff)::text END"""
    ctx.execute(f"""
        CREATE OR REPLACE FUNCTION public.{name} RETURNS TABLE ({columns})
        LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            WITH due AS (
                SELECT o.operation_id FROM public.router_operations o
                 WHERE o.receipt_retry_at <= statement_timestamp() AND o.receipt IS NULL
                   AND o.state IN ('admitted', 'reconciliation') {scope}
                 ORDER BY o.receipt_retry_at, o.operation_id
                 LIMIT 8 FOR UPDATE SKIP LOCKED
            )
            UPDATE public.router_operations o
               SET receipt_attempts = o.receipt_attempts + 1,
                   receipt_retry_at = CASE WHEN o.receipt_attempts < 11 THEN
                       statement_timestamp() + make_interval(secs => 15 * (1 << least(o.receipt_attempts, 5)::int))
                   END
              FROM due WHERE o.operation_id = due.operation_id
            RETURNING {fields}
        $$
    """)


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    _lease(ctx, scoped=True)
    ctx.execute(f"REVOKE ALL ON FUNCTION {_BATCH} FROM PUBLIC")
    # Old replicas during a rolling update must share exactly the same queue.
    ctx.execute(f"""
        CREATE OR REPLACE FUNCTION public.router_claim_receipts() RETURNS TABLE ({_COLUMNS})
        LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            SELECT b.operation_id, b.body, b.proof, b.attempt, b.last_attempt
              FROM public.router_claim_batch(false) b
        $$
    """)


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        _lease(ctx, scoped=False)
        ctx.execute(f"DROP FUNCTION {_BATCH}")
