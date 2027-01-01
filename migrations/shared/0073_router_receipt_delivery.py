"""Preserve a failed delivery on the original operation. Only Billing can settle it."""

from oxyde.migrations import MigrationContext

depends_on = "0072_router_key_access"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.execute("""
        ALTER TABLE public.router_operations
          ADD COLUMN receipt_wire_digest text,
          ADD COLUMN pending_receipt text,
          ADD COLUMN receipt_proof text,
          ADD COLUMN receipt_retry_at timestamptz,
          ADD COLUMN receipt_attempts bigint NOT NULL DEFAULT 0,
          ADD CONSTRAINT router_receipt_pending CHECK (
              (receipt_wire_digest IS NULL OR (receipt IS NOT NULL AND receipt_wire_digest ~ '^[0-9a-f]{64}$'))
              AND (pending_receipt IS NULL) = (receipt_proof IS NULL)
              AND (pending_receipt IS NULL OR (
                  octet_length(pending_receipt) BETWEEN 1 AND 8192 AND octet_length(receipt_proof) = 173
              ))
              AND (receipt_retry_at IS NULL OR (
                  pending_receipt IS NOT NULL AND receipt IS NULL AND state IN ('admitted', 'reconciliation')
              ))
          ) NOT VALID
    """)
    ctx.execute("""
        CREATE INDEX router_receipt_retry_idx ON public.router_operations (receipt_retry_at, operation_id)
        WHERE receipt_retry_at IS NOT NULL
    """)
    # Text preserves the exact decimal wire representation. Receipt validation and pricing
    # still belong to Billing. Never allow a retry to replace evidence or move its deadline.
    ctx.execute("""
        CREATE FUNCTION public.router_defer_receipt(body text, proof text, delay_seconds integer)
        RETURNS text LANGUAGE plpgsql STRICT SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $$
        DECLARE
            evidence jsonb;
            saved boolean;
        BEGIN
            IF octet_length(body) NOT BETWEEN 1 AND 8192 OR octet_length(proof) <> 173
               OR delay_seconds NOT BETWEEN 1 AND 86400 THEN
                RETURN 'refused';
            END IF;
            evidence := body::jsonb;
            IF jsonb_typeof(evidence) <> 'object'
                OR NOT (evidence ?& ARRAY['operation_id', 'outcome', 'usage'])
                OR coalesce(evidence->>'outcome', '') NOT IN ('completed','rejected','unknown')
                OR evidence - ARRAY['operation_id','outcome','usage','inference_units','proxy_connect_us',
                                    'proxy_connect_failed','proxy_attempt'] <> '{}'::jsonb THEN
                RETURN 'refused';
            END IF;
            UPDATE public.router_operations o
               SET pending_receipt = body, receipt_proof = proof,
                   receipt_retry_at = statement_timestamp() + make_interval(secs => delay_seconds)
             WHERE o.operation_id = evidence->>'operation_id' AND o.receipt IS NULL
               AND o.pending_receipt IS NULL AND o.state IN ('admitted', 'reconciliation')
            RETURNING true INTO saved;
            IF saved THEN
                RETURN 'deferred';
            END IF;
            -- Only an identical committed wire can stand in for a lost /finish reply.
            -- A matching ID, normalized JSON, or an independent decision is insufficient.
            RETURN coalesce((
                SELECT CASE
                    WHEN o.receipt_wire_digest = encode(sha256(convert_to(body, 'UTF8')), 'hex')
                        AND o.receipt IS NOT NULL AND o.held_rub = 0 AND (
                            (o.state = 'settled' AND o.usage_id IS NOT NULL AND evidence->>'outcome' = 'completed')
                            OR (o.state = 'rejected' AND evidence->>'outcome' = 'rejected')
                        ) THEN 'recorded'
                    WHEN o.pending_receipt = body AND o.receipt_proof = proof
                        AND o.receipt_retry_at IS NOT NULL THEN 'deferred'
                END FROM public.router_operations o WHERE o.operation_id = evidence->>'operation_id'
            ), 'refused');
        END
        $$
    """)
    # Lease in a single short transaction. A crashed worker never owns an operation permanently.
    ctx.execute("""
        CREATE FUNCTION public.router_claim_receipts()
        RETURNS TABLE (operation_id text, body text, proof text, attempt bigint, last_attempt boolean)
        LANGUAGE sql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            WITH due AS (
                SELECT o.operation_id FROM public.router_operations o
                 WHERE o.receipt_retry_at <= statement_timestamp() AND o.receipt IS NULL
                   AND o.state IN ('admitted', 'reconciliation')
                 ORDER BY o.receipt_retry_at, o.operation_id
                 LIMIT 8 FOR UPDATE SKIP LOCKED
            )
            UPDATE public.router_operations o
               SET receipt_attempts = o.receipt_attempts + 1,
                   receipt_retry_at = CASE WHEN o.receipt_attempts < 11 THEN
                       statement_timestamp() + make_interval(secs => 15 * (1 << least(o.receipt_attempts, 5)::int))
                   END
              FROM due WHERE o.operation_id = due.operation_id
            RETURNING o.operation_id::text, o.pending_receipt, o.receipt_proof, o.receipt_attempts, o.receipt_retry_at IS NULL
        $$
    """)
    # An obsolete worker cannot shorten a newer lease. Zero means stop for manual review.
    ctx.execute("""
        CREATE FUNCTION public.router_pause_receipt(id text, attempt bigint, delay_seconds integer)
        RETURNS void LANGUAGE sql VOLATILE STRICT SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            UPDATE public.router_operations o SET receipt_retry_at = CASE WHEN delay_seconds > 0 THEN
                greatest(o.receipt_retry_at, statement_timestamp() + make_interval(secs => delay_seconds))
                END
            WHERE o.operation_id = id AND o.receipt_attempts = attempt AND o.receipt_retry_at IS NOT NULL
              AND delay_seconds BETWEEN 0 AND 86400
        $$
    """)
    ctx.execute("""
        REVOKE ALL ON FUNCTION public.router_defer_receipt(text, text, integer), public.router_claim_receipts(),
            public.router_pause_receipt(text, bigint, integer) FROM PUBLIC
    """)


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.execute("LOCK TABLE public.router_operations IN ACCESS EXCLUSIVE MODE")
    ctx.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM public.router_operations WHERE pending_receipt IS NOT NULL) THEN
                RAISE EXCEPTION 'Cannot remove undelivered Router evidence';
            END IF;
        END $$
    """)
    ctx.execute("DROP FUNCTION public.router_pause_receipt(text,bigint,integer)")
    ctx.execute("DROP FUNCTION public.router_claim_receipts()")
    ctx.execute("DROP FUNCTION public.router_defer_receipt(text,text,integer)")
    ctx.execute("""
        ALTER TABLE public.router_operations DROP COLUMN receipt_retry_at,
            DROP COLUMN pending_receipt, DROP COLUMN receipt_proof, DROP COLUMN receipt_attempts,
            DROP COLUMN receipt_wire_digest
    """)
