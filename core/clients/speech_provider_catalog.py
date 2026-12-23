"""Единые множества имён провайдеров речи для валидации API и конфигов.

Профили Flow, каталог и проверка настроек компании используют типы речи
платформы. Модели Inference приходят из каталога размещений. Здесь заданы
форматы аудио, языки и доступные модели Cloud.ru.
"""

from __future__ import annotations

from typing import get_args

from core.clients.speech_override import SpeechProviderName, SpeechResponseFormat, VADProviderName
from core.config.models import INFERENCE_TTS_SAMPLE_RATE_IDS

STT_TTS_PROVIDER_IDS: frozenset[SpeechProviderName] = frozenset(get_args(SpeechProviderName))
VAD_PROVIDER_IDS: frozenset[VADProviderName] = frozenset(get_args(VADProviderName))
TTS_MIME_BY_FORMAT: dict[str, str] = {
    "wav": "audio/wav",
    "mp3": "audio/mpeg",
    "ogg": "audio/ogg",
    "pcm": "audio/L16",
    "lpcm": "audio/L16",
}

INFERENCE_TTS_FORMATS: tuple[SpeechResponseFormat, ...] = ("pcm", "wav")
VOICE_RESPONSE_FORMAT_IDS: frozenset[SpeechResponseFormat] = frozenset(get_args(SpeechResponseFormat))

# Языки для полей STT/TTS `language` в UI каталога (ISO 639-1): базовый набор +
# пополнение из synthesis_locale моделей Inference при сборке DTO.
BASE_SPEECH_LANGUAGE_IDS: tuple[str, ...] = ("ru", "en")

TTS_SAMPLE_RATE_IDS = INFERENCE_TTS_SAMPLE_RATE_IDS

VAD_SAMPLE_RATE_BASE_IDS: tuple[int, ...] = (8000, 16000)

# OpenAI-совместимый TTS (Cloud.ru tts-1 / tts-1-hd и аналоги).
CLOUD_RU_OPENAI_TTS_VOICE_IDS: tuple[str, ...] = (
    "alloy",
    "ash",
    "coral",
    "echo",
    "fable",
    "onyx",
    "nova",
    "sage",
    "shimmer",
)

# Cloud.ru Foundation Models API (см. CloudRuSTTConfig / CloudRuTTSBackendConfig).
CLOUD_RU_STT_API_MODEL_IDS: tuple[str, ...] = ("openai/whisper-large-v3",)
CLOUD_RU_TTS_API_MODEL_IDS: tuple[str, ...] = (
    "openai/tts-1",
    "openai/tts-1-hd",
)


def cloud_ru_stt_model_ids() -> list[str]:
    return list(CLOUD_RU_STT_API_MODEL_IDS)


def cloud_ru_tts_model_ids() -> list[str]:
    return list(CLOUD_RU_TTS_API_MODEL_IDS)


def validate_synthesis_output(provider: str | None, response_format: str | None, sample_rate: int | None) -> None:
    """Accept partial profiles. Validate again after inheritance."""
    formats = INFERENCE_TTS_FORMATS if provider == "inference" else VOICE_RESPONSE_FORMAT_IDS
    if response_format is not None and response_format not in formats:
        raise ValueError(f"Unsupported speech format {response_format!r} for {provider!r}")
    if provider == "inference" and sample_rate is not None and sample_rate not in INFERENCE_TTS_SAMPLE_RATE_IDS:
        raise ValueError(f"Unsupported TTS sample rate {sample_rate} for {provider!r}")
