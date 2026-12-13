"""Keep exact JSON number representations in the hashed workflow journal."""

depends_on = "0018_chat_project_lifecycle"


def upgrade(ctx):
    ctx.alter_column("workflow_events", "state_delta", column_type={"kind": "text"}, db_type="TEXT")
    ctx.alter_column("workflow_snapshots", "state_json", column_type={"kind": "text"}, db_type="TEXT")


def downgrade(ctx):
    ctx.execute("ALTER TABLE workflow_events ALTER COLUMN state_delta TYPE JSONB USING state_delta::jsonb")
    ctx.execute("ALTER TABLE workflow_snapshots ALTER COLUMN state_json TYPE JSONB USING state_json::jsonb")
