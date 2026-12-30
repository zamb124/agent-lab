"""Allow bank transfers in orders and unique bank operation claims."""

from oxyde.migrations import MigrationContext

depends_on = "0059_payment_review"


def upgrade(ctx: MigrationContext) -> None:
    ctx.alter_enum_type(
        "payment_provider_type_enum",
        old_values=["tinkoff", "grant", "yoomoney"],
        new_values=["tinkoff", "grant", "invoice", "yoomoney"],
    )
    ctx.execute("ALTER TYPE payment_provider_type_enum ADD VALUE IF NOT EXISTS 'invoice' AFTER 'grant'")


def downgrade(_ctx: MigrationContext) -> None:
    raise RuntimeError("Invoices and external payment claims may reference this enum value")
