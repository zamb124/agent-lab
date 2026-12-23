"""Detection thresholds belong to VAD. Company overrides cover recognition and synthesis."""

from oxyde.migrations import MigrationContext

depends_on = "0045_inference_gigaam_revision"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    ctx.drop_column("company_voice_providers", "threshold")


def downgrade(ctx: MigrationContext) -> None:
    ctx.execute("ALTER TABLE company_voice_providers ADD COLUMN threshold DOUBLE PRECISION")
