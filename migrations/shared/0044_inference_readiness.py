"""A published generation can serve only while its runtime renews readiness."""

from oxyde.migrations import MigrationContext

depends_on = "0043_inference_provider_ids"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.execute("ALTER TABLE inference_models ADD COLUMN ready_until TIMESTAMPTZ")


def downgrade(ctx: MigrationContext) -> None:
    ctx.drop_column("inference_models", "ready_until")
