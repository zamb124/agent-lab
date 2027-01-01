"""Read recent Free rate limits without scanning completed, paid or BYOK traffic."""

from oxyde.migrations import MigrationContext

depends_on = "0077_router_admission_context"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.execute("""
        CREATE INDEX router_free_pauses_idx
        ON public.router_operations ((tariff->>'provider'), updated_at DESC)
        WHERE tariff->>'source' = 'platform_free'
          AND state = 'rejected' AND receipt ? 'provider_retry_after'
    """)


def downgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("DROP INDEX public.router_free_pauses_idx")
