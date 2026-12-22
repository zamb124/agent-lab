from __future__ import annotations

from core.config.models import (
    ProviderLitserveInfraConfig,
    ProviderLitserveSTTModelEntry,
    ProviderLitserveTTSModelEntry,
    ProviderLitserveVADModelEntry,
)


def audio_config(unique_id: str) -> ProviderLitserveInfraConfig:
    return ProviderLitserveInfraConfig(
        stt_models=[
            ProviderLitserveSTTModelEntry(
                api_model_id=f"gigaam-{unique_id}",
                hf_model_id="ai-sage/GigaAM-v3",
                revision="e2e_rnnt",
            ),
        ],
        tts_models=[
            ProviderLitserveTTSModelEntry(
                api_model_id=f"qwen-tts-{unique_id}",
                hf_model_id="Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
                voice="serena",
                sample_rate=24000,
            ),
        ],
        vad_models=[
            ProviderLitserveVADModelEntry(
                api_model_id=f"silero-{unique_id}",
                hf_model_id="snakers4/silero-vad",
                sample_rate=16000,
                threshold=0.5,
            ),
        ],
    )
