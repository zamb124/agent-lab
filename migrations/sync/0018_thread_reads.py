"""Персональная отметка чтения ветки и доступ к последней реплике."""

from oxyde.migrations import MigrationContext

depends_on = "0017_reply_decision"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute("""
        CREATE TABLE sync_thread_reads (
            thread_id VARCHAR(64) NOT NULL REFERENCES sync_threads(thread_id) ON DELETE CASCADE,
            user_id VARCHAR(200) NOT NULL,
            message_id VARCHAR(64) NOT NULL,
            sent_at TIMESTAMPTZ NOT NULL,
            PRIMARY KEY(thread_id, user_id)
        )
    """)
    ctx.execute("""
        CREATE INDEX ix_sync_messages_thread_position ON sync_messages (thread_id, sent_at, message_id)
        WHERE thread_id IS NOT NULL AND deleted_at IS NULL
    """)


def downgrade(ctx: MigrationContext) -> None:
    ctx.execute("DROP INDEX ix_sync_messages_thread_position")
    ctx.execute("DROP TABLE sync_thread_reads")
