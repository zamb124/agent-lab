"""Shared platform model choices for company speech, independent of the calling API."""

from core.ai.company_settings.schema import CUSTOM_PROVIDER_REF_PREFIX
from core.ai.providers import AICapability, validate_platform_provider_for_capability
from core.clients.speech_provider_catalog import cloud_ru_stt_model_ids, cloud_ru_tts_model_ids
from core.models.inference_model import inference_catalog_entries


async def speech_models() -> dict[AICapability, dict[str, list[str]]]:
    entries = await inference_catalog_entries()
    return {
        AICapability.VOICE_STT: {
            "inference": [model.api_model_id for model in entries.stt],
            "cloud_ru": cloud_ru_stt_model_ids(),
        },
        AICapability.VOICE_TTS: {
            "inference": [model.api_model_id for model in entries.tts],
            "cloud_ru": cloud_ru_tts_model_ids(),
        },
        AICapability.VOICE_VAD: {"inference": [model.api_model_id for model in entries.vad]},
    }


async def validate_speech_selection(
    capability: AICapability, provider: str, model: str | None, *, voice_label: str,
) -> None:
    # The complete company profile checks custom references and their capabilities.
    if provider.startswith(CUSTOM_PROVIDER_REF_PREFIX):
        return
    _ = validate_platform_provider_for_capability(provider, capability)
    if model and model not in (await speech_models())[capability].get(provider, []):
        label = voice_label if provider == "inference" else provider
        raise ValueError(f"Unknown model {label}: {model!r}")
