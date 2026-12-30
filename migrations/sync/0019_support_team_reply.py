"""Сторона реплики определяется при отправке. У старых сообщений сторона неизвестна."""

from oxyde.migrations import MigrationContext

depends_on = "0018_thread_reads"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE sync_messages ADD COLUMN support_team_reply BOOLEAN")


def downgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE sync_messages DROP COLUMN support_team_reply")
