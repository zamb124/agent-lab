"""Recover the public method and authorization binding of a signed, pending direct receipt."""

from oxyde.migrations import MigrationContext

depends_on = "0081_router_direct_receipt"

_SIGNATURE = "public.router_pending_byok(text,text)"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("""
        CREATE FUNCTION public.router_pending_byok(p_id text, p_proof text)
        RETURNS TABLE(method text, binding text)
        LANGUAGE sql STABLE STRICT SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
            SELECT o.endpoint::text, o.network_path->>'settlement_digest'
              FROM public.router_operations o
             WHERE o.operation_id = p_id AND o.receipt_proof = p_proof AND o.pending_receipt IS NOT NULL
               AND o.receipt IS NULL AND o.network_path->>'settlement_digest' IS NOT NULL
        $$
    """)
    ctx.execute(f"REVOKE ALL ON FUNCTION {_SIGNATURE} FROM PUBLIC")


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute(f"DROP FUNCTION {_SIGNATURE}")
