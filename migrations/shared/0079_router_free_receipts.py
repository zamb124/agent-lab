"""Allow the signed Free provider pause to survive a delivery outage."""

from oxyde.migrations import MigrationContext

depends_on = "0078_router_free_pauses"


# Preserve the existing function identity and restricted EXECUTE grants across both directions.
# The SQL checks the envelope before queueing. The worker verifies the proof, Billing settles it.
_PAUSE_CHECK = """
            IF evidence ? 'provider_retry_after' AND (
                evidence->>'outcome' <> 'rejected'
                OR evidence->'usage' IS DISTINCT FROM 'null'::jsonb
                OR evidence ?| ARRAY['inference_units', 'proxy_connect_failed']
                OR jsonb_typeof(evidence->'provider_retry_after') IS DISTINCT FROM 'number'
                OR CASE WHEN evidence->>'provider_retry_after' ~ '^[1-9][0-9]{0,4}$'
                        THEN (evidence->>'provider_retry_after')::int > 86400 ELSE true END
            ) THEN
                RETURN 'refused';
            END IF;
"""


def _replace(ctx: MigrationContext, *, free_pauses: bool) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("SET LOCAL lock_timeout = '2s'")
    sql = """
        CREATE OR REPLACE FUNCTION public.router_defer_receipt(body text, proof text, delay_seconds integer)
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
                                    'proxy_connect_failed','proxy_attempt'@pause_field@] <> '{}'::jsonb THEN
                RETURN 'refused';
            END IF;
            @pause_check@
            UPDATE public.router_operations o
               SET pending_receipt = body, receipt_proof = proof,
                   receipt_retry_at = statement_timestamp() + make_interval(secs => delay_seconds)
             WHERE o.operation_id = evidence->>'operation_id' AND o.receipt IS NULL
               @pause_source@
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
    """
    source = "AND (NOT (evidence ? 'provider_retry_after') OR o.tariff->>'source' = 'platform_free')"
    ctx.execute(
        sql.replace("@pause_field@", ", 'provider_retry_after'" if free_pauses else "")
        .replace("@pause_check@", _PAUSE_CHECK if free_pauses else "")
        .replace("@pause_source@", source if free_pauses else "")
    )


def upgrade(ctx: MigrationContext) -> None:
    _replace(ctx, free_pauses=True)


def downgrade(ctx: MigrationContext) -> None:
    _replace(ctx, free_pauses=False)
