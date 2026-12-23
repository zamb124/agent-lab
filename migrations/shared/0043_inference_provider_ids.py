"""Normalize persisted provider references. Preserve all unrelated tenant settings."""

from oxyde.migrations import MigrationContext

depends_on = "0042_inference_replacements"


def upgrade(ctx: MigrationContext) -> None:
    if ctx.dialect != "postgres":
        return
    ctx.execute("SET LOCAL lock_timeout = '2s'")
    # Conflicting catalog identities must abort the transaction.
    ctx.execute("""
        UPDATE ai_models SET provider='inference', ai_model_id='inference:' || model_id
        WHERE provider IN ('provider_litserve', 'litserve')
    """)
    ctx.execute("""
        UPDATE company_voice_providers SET provider='inference'
        WHERE provider IN ('provider_litserve', 'litserve', 'silero_local')
    """)
    ctx.execute("""
        UPDATE inference_models SET params=params - 'backend' - 'revision'
        WHERE kind='vad' AND params ?| ARRAY['backend','revision']
    """)
    for scope in ("embedding", "rerank", "voice_stt", "voice_tts", "voice_vad"):
        ctx.execute(f"""
            UPDATE companies SET metadata=jsonb_set(
                metadata, ARRAY['ai_providers','{scope}','provider'], to_jsonb('inference'::text), false
            )
            WHERE metadata #>> ARRAY['ai_providers','{scope}','provider']
                  IN ('provider_litserve', 'litserve', 'silero_local')
        """)


def downgrade(ctx: MigrationContext) -> None:
    raise RuntimeError("Provider identity consolidation requires a pre-migration snapshot")
