from __future__ import annotations

from core.config.models import (
    GIGAAM_CODE_REVISION,
    InferenceInfraConfig,
    InferenceSTTModelEntry,
    InferenceTTSModelEntry,
    InferenceVADModelEntry,
)


def audio_config(unique_id: str) -> InferenceInfraConfig:
    return InferenceInfraConfig(
        stt_models=[
            InferenceSTTModelEntry(
                api_model_id=f"gigaam-{unique_id}",
                hf_model_id="ai-sage/GigaAM-v3",
                revision=GIGAAM_CODE_REVISION,
            ),
        ],
        tts_models=[
            InferenceTTSModelEntry(
                api_model_id=f"qwen-tts-{unique_id}",
                hf_model_id="Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
                voice="serena",
                sample_rate=24000,
            ),
        ],
        vad_models=[
            InferenceVADModelEntry(
                api_model_id=f"silero-{unique_id}",
                hf_model_id="snakers4/silero-vad",
                sample_rate=16000,
                threshold=0.5,
            ),
        ],
    )
