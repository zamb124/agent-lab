"""Reserve public model names across capabilities and removed placements."""

from oxyde.migrations import MigrationContext

depends_on = "0047_company_speech_profiles"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
    # Keep the spelling referenced by Flows and existing indexes. A collision
    # requires an explicit operator decision before any rows can be merged.
    ctx.execute("CREATE UNIQUE INDEX inference_api_model_name ON inference_models (lower(api_model_id))")


def downgrade(ctx: MigrationContext) -> None:
    ctx.execute("DROP INDEX inference_api_model_name")
