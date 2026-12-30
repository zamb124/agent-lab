"""Факты ответа команды и ожидания без хранения текста в обработчике очереди."""

from oxyde.migrations import MigrationContext

depends_on = "0014_question_state"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute("""
        ALTER TABLE sync_threads ADD COLUMN activity_at TIMESTAMPTZ,
            ADD COLUMN waiting_since TIMESTAMPTZ, ADD COLUMN first_answered_at TIMESTAMPTZ,
            ADD COLUMN response_pending BOOLEAN NOT NULL DEFAULT FALSE
    """)
    ctx.execute("""
        CREATE INDEX ix_sync_response_pending ON sync_threads (activity_at, thread_id)
        WHERE response_pending
    """)


def downgrade(ctx: MigrationContext) -> None:
    ctx.execute("""
        ALTER TABLE sync_threads DROP COLUMN activity_at, DROP COLUMN waiting_since,
            DROP COLUMN first_answered_at, DROP COLUMN response_pending
    """)
