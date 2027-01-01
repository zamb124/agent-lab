"""Persist the published tool program and its declared result schema."""

depends_on = "0029_tool_exception_as_response"


def upgrade(ctx):
    ctx.execute("ALTER TABLE tools ADD COLUMN output_schema JSONB, ADD COLUMN program_id TEXT")


def downgrade(ctx):
    ctx.execute("ALTER TABLE tools DROP COLUMN program_id, DROP COLUMN output_schema")
