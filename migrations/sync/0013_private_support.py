"""Личное обращение имеет самостоятельную аудиторию и историю."""

from oxyde.migrations import MigrationContext

depends_on = "0012_support_threads"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE sync_channels ADD COLUMN support_requester_id VARCHAR(64)")
    ctx.execute("DROP INDEX uq_sync_support_company")
    ctx.execute("""
        CREATE UNIQUE INDEX uq_sync_support_company ON sync_channels(company_id)
        WHERE channel_type = 'support' AND support_requester_id IS NULL
    """)
    ctx.execute("""
        CREATE UNIQUE INDEX uq_sync_support_requester ON sync_channels(company_id, support_requester_id)
        WHERE support_requester_id IS NOT NULL
    """)


def downgrade(ctx: MigrationContext) -> None:
    _ = ctx
    raise RuntimeError("Private histories cannot be converted into shared channels.")
