"""Preserve model IDs and operator intent. A process must prove readiness on startup."""

from oxyde.migrations import MigrationContext

depends_on = "0040_router_selection_terms"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.execute("ALTER TABLE provider_litserve_models RENAME TO inference_models")
    ctx.execute("ALTER TABLE inference_models ADD COLUMN generation TEXT")
    ctx.execute("ALTER TABLE inference_models ADD COLUMN artifact_revision TEXT")
    ctx.execute("ALTER TABLE inference_models ADD COLUMN artifact_digest TEXT")
    ctx.execute("UPDATE inference_models SET status='pending' WHERE status IN ('ready','downloading')")
    ctx.execute("CREATE INDEX inference_queue_idx ON inference_models (status, created_at)")


def downgrade(ctx: MigrationContext) -> None:
    ctx.execute("UPDATE inference_models SET status='pending' WHERE status='warming'")
    ctx.execute("DROP INDEX inference_queue_idx")
    ctx.drop_column("inference_models", "artifact_digest")
    ctx.drop_column("inference_models", "artifact_revision")
    ctx.drop_column("inference_models", "generation")
    ctx.execute("ALTER TABLE inference_models RENAME TO provider_litserve_models")
