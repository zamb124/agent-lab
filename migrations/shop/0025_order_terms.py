"""Снимок условий покупки и уникальность повторной отправки в пределах покупателя."""

from oxyde.migrations import MigrationContext

depends_on = "0024_instants"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE shop_orders ADD COLUMN seller_snapshot JSONB NOT NULL DEFAULT '{}'::jsonb")
    ctx.execute(
        "CREATE UNIQUE INDEX shop_orders_checkout_once ON shop_orders (shop_id, customer_id, idempotency_key) "
        + "WHERE idempotency_key <> '' AND seller_snapshot <> '{}'::jsonb"
    )
