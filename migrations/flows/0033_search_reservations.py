"""Spend a guest allowance in the same transaction that accepts its durable task."""

from oxyde.migrations import MigrationContext

depends_on = "0032_tool_dependencies"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute("""
        CREATE TABLE public_search_reservations (
            reservation_id VARCHAR(255) PRIMARY KEY,
            client_key VARCHAR(255) NOT NULL,
            slot VARCHAR(255) NOT NULL,
            units INTEGER NOT NULL CHECK (units > 0),
            spent BOOLEAN NOT NULL DEFAULT FALSE,
            expires_at TIMESTAMPTZ NOT NULL,
            UNIQUE (client_key, slot)
        )
    """)
    ctx.execute("CREATE INDEX search_reservations_expiry ON public_search_reservations (expires_at)")


def downgrade(ctx: MigrationContext) -> None:
    ctx.execute("DROP TABLE public_search_reservations")
