"""Keep archived conversations searchable and preserve move history."""

from oxyde.migrations import MigrationContext

depends_on = "0017_evaluation_node_references"


def upgrade(ctx: MigrationContext) -> None:
    ctx.execute(
        "ALTER TABLE chat_projects ADD COLUMN revision integer NOT NULL DEFAULT 1, ADD COLUMN archived boolean NOT NULL DEFAULT false"
    )
    ctx.execute("""
        CREATE TABLE chat_project_moves (
            move_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            company_id text NOT NULL, user_id text NOT NULL, session_id text NOT NULL,
            previous_project_id text, project_id text NOT NULL,
            moved_at timestamptz NOT NULL DEFAULT now()
        )
    """)


def downgrade(ctx: MigrationContext) -> None:
    ctx.execute("DROP TABLE chat_project_moves")
    ctx.execute("ALTER TABLE chat_projects DROP COLUMN revision, DROP COLUMN archived")
