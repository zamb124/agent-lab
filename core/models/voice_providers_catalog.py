"""DTO и сборка каталога провайдеров речи (общие для frontend и flows)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import TYPE_CHECKING, ClassVar, Protocol

from pydantic import BaseModel, ConfigDict, Field

from core.clients.speech_provider_catalog import (
    BASE_SPEECH_LANGUAGE_IDS,
    CLOUD_RU_OPENAI_TTS_VOICE_IDS,
    INFERENCE_TTS_FORMATS,
    STT_TTS_PROVIDER_IDS,
    TTS_SAMPLE_RATE_IDS,
    VAD_PROVIDER_IDS,
    VAD_SAMPLE_RATE_BASE_IDS,
    VOICE_RESPONSE_FORMAT_IDS,
    cloud_ru_stt_model_ids,
    cloud_ru_tts_model_ids,
)
from core.config.models import (
    QWEN3_TTS_CUSTOM_VOICE_SPEAKERS,
)
from core.models.base import StrictBaseModel

if TYPE_CHECKING:
    from core.models.inference_model import InferenceCatalogEntries


class _InferenceModelWithApiId(Protocol):
    api_model_id: str


class TtsModelVoiceHint(BaseModel):
    """Доступные голоса и голос по умолчанию для модели синтеза речи."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    api_model_id: str
    default_voice: str | None = None
    voice_ids: list[str] = Field(default_factory=list)


class VoiceProvidersCatalogPayload(StrictBaseModel):
    pass


class VoiceProvidersCatalogDTO(BaseModel):
    """Ответ GET .../voice-providers/catalog (без конфиденциальных данных из conf)."""

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    stt_tts_provider_ids: list[str] = Field(default_factory=list)
    response_format_ids: list[str] = Field(default_factory=list)
    stt_inference_models: list[str] = Field(default_factory=list)
    tts_inference_models: list[str] = Field(default_factory=list)
    tts_inference_voice_hints: list[TtsModelVoiceHint] = Field(default_factory=list)
    cloud_ru_stt_models: list[str] = Field(default_factory=list)
    cloud_ru_tts_models: list[str] = Field(default_factory=list)
    speech_language_ids: list[str] = Field(default_factory=list)
    vad_provider_ids: list[str] = Field(default_factory=list)
    tts_sample_rate_ids: list[int] = Field(default_factory=list)
    vad_sample_rate_ids: list[int] = Field(default_factory=list)
    inference_tts_format_ids: list[str] = Field(default_factory=list)
    cloud_ru_tts_voice_ids: list[str] = Field(default_factory=list)


def build_voice_providers_catalog_dto(
    entries: "InferenceCatalogEntries",
) -> VoiceProvidersCatalogDTO:
    """Собирает каталог: статические allowlist из speech_provider_catalog, Inference из PG-каталога."""

    def _pull_ids(items: Sequence[_InferenceModelWithApiId]) -> list[str]:
        return [entry.api_model_id for entry in items]

    stt_models = list(entries.stt)
    tts_models = list(entries.tts)
    voice_hints: list[TtsModelVoiceHint] = []
    for tts in tts_models:
        voice_ids = sorted(QWEN3_TTS_CUSTOM_VOICE_SPEAKERS)
        voice_hints.append(
            TtsModelVoiceHint(
                api_model_id=tts.api_model_id,
                default_voice=tts.voice,
                voice_ids=voice_ids,
            )
        )

    speech_langs: set[str] = set(BASE_SPEECH_LANGUAGE_IDS)
    for tts in tts_models:
        loc = tts.synthesis_locale
        if loc is None:
            continue
        base = loc.strip().lower().split("-")[0].split("_")[0]
        if len(base) >= 2:
            speech_langs.add(base[:2])

    vad_rates: set[int] = set(VAD_SAMPLE_RATE_BASE_IDS)
    for vad in entries.vad:
        sr = vad.sample_rate
        if sr is not None:
            vad_rates.add(sr)

    return VoiceProvidersCatalogDTO(
        stt_tts_provider_ids=sorted(STT_TTS_PROVIDER_IDS),
        response_format_ids=sorted(VOICE_RESPONSE_FORMAT_IDS),
        inference_tts_format_ids=list(INFERENCE_TTS_FORMATS),
        stt_inference_models=_pull_ids(stt_models),
        tts_inference_models=_pull_ids(tts_models),
        tts_inference_voice_hints=voice_hints,
        cloud_ru_stt_models=cloud_ru_stt_model_ids(),
        cloud_ru_tts_models=cloud_ru_tts_model_ids(),
        speech_language_ids=sorted(speech_langs),
        vad_provider_ids=sorted(VAD_PROVIDER_IDS),
        tts_sample_rate_ids=list(TTS_SAMPLE_RATE_IDS),
        vad_sample_rate_ids=sorted(vad_rates),
        cloud_ru_tts_voice_ids=list(CLOUD_RU_OPENAI_TTS_VOICE_IDS),
    )
