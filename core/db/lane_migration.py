"""Схема квитанций команд для баз сервисов, подключённых к relay."""

from oxyde.migrations import MigrationContext


def create_lane_tables(ctx: MigrationContext) -> None:
    ctx.execute("""
        CREATE TABLE lane_cursors (
            lane_id VARCHAR(200) PRIMARY KEY,
            company_id VARCHAR(100) NOT NULL,
            last_seq BIGINT NOT NULL DEFAULT 0,
            updated_at TIMESTAMPTZ NOT NULL
        )
    """)
    ctx.execute("""
        CREATE TABLE lane_commits (
            lane_commit_id VARCHAR(64) PRIMARY KEY,
            company_id VARCHAR(100) NOT NULL,
            lane_id VARCHAR(200) NOT NULL,
            lane_seq BIGINT NOT NULL,
            idempotency_key VARCHAR(128) NOT NULL,
            command_type VARCHAR(200) NOT NULL,
            actor_user_id VARCHAR(100) NOT NULL,
            result_payload JSONB NOT NULL,
            events JSONB NOT NULL,
            published_at TIMESTAMPTZ,
            created_at TIMESTAMPTZ NOT NULL,
            UNIQUE (company_id, idempotency_key),
            UNIQUE (lane_id, lane_seq)
        )
    """)
    ctx.execute(
        "CREATE INDEX lane_commits_unpublished_idx ON lane_commits (created_at) WHERE published_at IS NULL"
    )
    ctx.execute("CREATE INDEX lane_commits_published_idx ON lane_commits (published_at)")


def drop_lane_tables(ctx: MigrationContext) -> None:
    ctx.execute("DROP TABLE lane_commits")
    ctx.execute("DROP TABLE lane_cursors")
