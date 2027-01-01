"""Resume delivery of a System case from Billing after an interrupted Worktracker call."""

from oxyde.migrations import MigrationContext

depends_on = "0072_router_receipt_delivery"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.execute("""
        ALTER TABLE public.router_operations ADD COLUMN review_ticket_id varchar(255),
            ADD COLUMN review_retry_at timestamptz, ADD COLUMN review_reported_at timestamptz
    """)
    ctx.execute("""
        CREATE INDEX router_review_delivery_idx ON public.router_operations
            (coalesce(review_retry_at, created_at), operation_id)
        WHERE state = 'reconciliation' AND review_stage > 0 AND review_reported_at IS NULL
    """)


def downgrade(ctx: MigrationContext) -> None:
    _ = ctx
    raise RuntimeError("Preserve references to System reviews. Repair delivery with a forward migration.")
