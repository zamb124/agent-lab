"""Pin the catalog seed to the approved GigaAM build without changing custom deployments."""

from oxyde.migrations import MigrationContext

depends_on = "0044_inference_readiness"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect == "postgres":
        ctx.execute("SET LOCAL lock_timeout = '2s'")
        ctx.execute("""
            UPDATE inference_models SET params=jsonb_set(
                params, '{revision}', to_jsonb('7655ad717f8122257385bb4b2f373db3697e8680'::text)
            )
            WHERE kind='stt' AND hf_model_id='ai-sage/GigaAM-v3' AND artifact_revision IS NULL
                AND COALESCE(params->>'backend','gigaam')='gigaam'
                AND COALESCE(params->>'revision','e2e_rnnt')='e2e_rnnt'
        """)


def downgrade(ctx: MigrationContext) -> None:
    raise RuntimeError("Restore the catalog snapshot to recover mutable revision references")
