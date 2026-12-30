"""Видимость зарегистрированной задачи ограничена участниками очереди."""

from oxyde.migrations import MigrationContext

depends_on = "0008_lanes"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE work_items ADD COLUMN queue_only BOOLEAN NOT NULL DEFAULT FALSE")


def downgrade(ctx: MigrationContext) -> None:
    ctx.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT FROM work_items WHERE queue_only) THEN
                RAISE EXCEPTION 'Cannot remove access control for restricted work items';
            END IF;
        END $$;
    """)
    ctx.execute("ALTER TABLE work_items DROP COLUMN queue_only")
