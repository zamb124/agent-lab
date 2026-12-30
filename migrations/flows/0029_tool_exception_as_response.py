"""Allow individual tool bindings to opt out of returning errors to the agent."""

depends_on = "0028_incremental_a2a"


def upgrade(ctx):
    ctx.execute("ALTER TABLE tools ADD COLUMN tool_exception_as_response BOOLEAN NOT NULL DEFAULT TRUE")


def downgrade(ctx):
    ctx.execute("ALTER TABLE tools DROP COLUMN tool_exception_as_response")
