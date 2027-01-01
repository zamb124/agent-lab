"""A library program owns its nested program documents, just like a flow node."""

from oxyde.migrations import MigrationContext

depends_on = "0031_embed_tool_programs"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE tools ADD COLUMN tools JSONB NOT NULL DEFAULT '[]'::jsonb")


def downgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE tools DROP COLUMN tools")
