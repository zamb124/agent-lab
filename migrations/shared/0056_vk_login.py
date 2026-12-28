"""Разрешить VK ID в user_providers и auth_sessions."""

from oxyde.migrations import MigrationContext

depends_on = "0055_retire_replaced_cron"


def upgrade(ctx: MigrationContext) -> None:
    # Миграция 0009 добавляла badge прямым SQL. Восстанавливаем его и в состоянии replay.
    ctx.alter_enum_type(
        "auth_provider_enum",
        old_values=["yandex", "google", "github", "apple", "demo"],
        new_values=["yandex", "vk", "google", "github", "apple", "demo", "badge"],
    )
    ctx.execute("ALTER TYPE auth_provider_enum ADD VALUE IF NOT EXISTS 'vk' AFTER 'yandex'")


def downgrade(_ctx: MigrationContext) -> None:
    raise RuntimeError("VK identities and sessions may reference this enum value")
