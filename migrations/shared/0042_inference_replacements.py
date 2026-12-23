"""Keep the serving profile available until a warmed generation wins publication."""

from oxyde.migrations import MigrationContext

depends_on = "0041_inference_placements"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.execute("ALTER TABLE inference_models ADD COLUMN candidate_id TEXT")
    ctx.execute("ALTER TABLE inference_models ADD COLUMN candidate_status TEXT NOT NULL DEFAULT 'idle'")
    ctx.execute("ALTER TABLE inference_models ADD COLUMN candidate JSONB")
    ctx.execute("ALTER TABLE inference_models ADD COLUMN previous JSONB")
    ctx.execute("ALTER TABLE inference_models ADD COLUMN candidate_error TEXT")


def downgrade(ctx: MigrationContext) -> None:
    for column in ("candidate_error", "previous", "candidate", "candidate_status", "candidate_id"):
        ctx.drop_column("inference_models", column)
