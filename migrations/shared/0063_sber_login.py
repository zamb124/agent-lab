"""Сбер ID в сессиях и привязках пользователей платформы."""

from oxyde.migrations import MigrationContext

depends_on = "0062_payment_reconciliation"


def upgrade(ctx: MigrationContext) -> None:
    ctx.alter_enum_type(
        "auth_provider_enum",
        old_values=["yandex", "vk", "google", "github", "apple", "demo", "badge"],
        new_values=["yandex", "vk", "sber", "google", "github", "apple", "demo", "badge"],
    )
    ctx.execute("ALTER TYPE auth_provider_enum ADD VALUE IF NOT EXISTS 'sber' AFTER 'vk'")


def downgrade(_ctx: MigrationContext) -> None:
    raise RuntimeError("Sber ID identities and sessions may reference this enum value")
