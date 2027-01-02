"""Let the receipt worker advance the existing review queue without reading tenant data."""

from oxyde.migrations import MigrationContext

depends_on = "0089_local_retrieval"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("""
        CREATE FUNCTION public.router_review_pending() RETURNS boolean
        LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
        BEGIN
            -- The same bounded SKIP LOCKED transition as Idle. A crash before
            -- delivery cannot clear the signal. Never return individual rows.
            PERFORM public.router_review_due(NULL);
            RETURN EXISTS (
                SELECT FROM public.router_operations
                WHERE state = 'reconciliation' AND review_stage > 0 AND review_reported_at IS NULL
            );
        END
        $$
    """)
    ctx.execute("REVOKE ALL ON FUNCTION public.router_review_pending() FROM PUBLIC")


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("DROP FUNCTION public.router_review_pending()")
