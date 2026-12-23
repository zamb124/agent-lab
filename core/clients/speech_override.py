"""SpeechOverride: единый контракт per-call/per-process переопределения речи.

Один dataclass для STT/TTS/VAD. Любое не-None поле побеждает
per-company-настройку и deployment-default. Используется одинаково:

* в voice WS session — собирается из query/headers коннекта;
* в flows transcribe_node / tts_node — собирается из node.config;
* в eval-фасадах `transcribe_audio` / `synthesize_speech` —
  собирается из kwargs;
* в sync MediaTranscriber и NETWORKLE batch — собирается из параметров батча.

Резолв в трёх слоях (Zero-Guess, см. ``core.clients.voice_resolver``):

1. Per-call/per-process: значение поля из ``SpeechOverride``.
2. Per-company: профиль речи в ``CompanyAIProviders``.
3. Deployment-default: ``settings.voice.<kind>``.

Если итоговое значение пустое — ``raise ValueError`` (никаких неявных
дефолтов). См. ``voice.mdc`` и ``architecture.mdc``.
"""

from __future__ import annotations

from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from core.clients.tts_pronunciation.models import PronunciationRule
from core.types import SpeechProvider as SpeechProviderName
from core.types import VadProvider as VADProviderName
from core.types import model_json_object

SpeechResponseFormat = Literal["wav", "mp3", "ogg", "pcm", "lpcm"]
"""Допустимые форматы аудио ответа TTS."""

SpeechOverrideProviderName = SpeechProviderName | VADProviderName
"""Провайдер, допустимый в общем SpeechOverride для STT/TTS/VAD."""


def speech_provider_changed(base: str | None, selected: str | None) -> bool:
    """Provider-specific options can only be inherited within a backend."""
    return bool(base and selected and base != selected)


class SpeechOverride(BaseModel):
    """Per-call/per-process переопределение настроек речи.

    Все поля — опциональны. Любое не-None побеждает то, что указано в
    ``CompanyAIProviders``, и ``settings.voice.<kind>``.

    Один объект используется тремя фабриками (STT/TTS/VAD); каждая
    читает только свои поля. Лишние поля игнорируются.
    """

    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    provider: SpeechOverrideProviderName | None = Field(
        default=None,
        description=(
            "Имя провайдера речи. "
        ),
    )
    model: str | None = Field(
        default=None,
        description=(
            "OpenAI-совместимый id модели у провайдера "
            "(например `gigaam-v3` для inference STT, `qwen3-tts-1.7b-customvoice-ru` для inference TTS)."
        ),
    )
    voice: str | None = Field(
        default=None,
        description="Голос для TTS (например `alloy`, `af_bella`, `ermil`).",
    )
    language: str | None = Field(
        default=None,
        description=(
            "ISO-код языка для STT (например `ru`, `en`). Для TTS провайдера "
            "`inference` участвует в выборе модели в PG-каталоге `inference_models`: "
            "запись с `synthesis_locale`, совпадающим с этим кодом, заменяет tier-default."
        ),
    )
    sample_rate: int | None = Field(
        default=None,
        gt=0,
        description="Частота дискретизации для VAD/TTS (Гц).",
    )
    threshold: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Порог детекции речи для VAD.",
    )
    response_format: SpeechResponseFormat | None = Field(
        default=None,
        description="Формат аудио ответа TTS.",
    )
    timeout_s: float | None = Field(
        default=None,
        gt=0.0,
        description="Таймаут одного HTTP-запроса в секундах.",
    )
    pronunciation_rules: list["PronunciationRule"] | None = Field(
        default=None,
        description=(
            "Per-call правила произношения TTS. Накладываются поверх platform + "
            "company правил (append). Если ``pronunciation_replace=True`` — "
            "полностью заменяют platform+company."
        ),
    )
    pronunciation_replace: bool = Field(
        default=False,
        description=(
            "Если True — per-call ``pronunciation_rules`` заменяют platform+company; "
            "если False (по умолчанию) — append поверх."
        ),
    )


class VoiceSessionQuery(BaseModel):
    """Shared voice WebSocket contract. The authenticated company is bound separately."""

    model_config: ClassVar[ConfigDict] = ConfigDict(str_strip_whitespace=True)

    stt_provider_name: SpeechProviderName | None = None
    stt_model: str | None = Field(default=None, min_length=1)
    stt_language: str | None = None
    tts_provider_name: SpeechProviderName | None = None
    tts_model: str | None = Field(default=None, min_length=1)
    tts_voice: str | None = None
    tts_language: str | None = None
    tts_sample_rate: int | None = Field(default=None, gt=0)
    tts_response_format: SpeechResponseFormat | None = None
    vad_provider_name: VADProviderName | None = None
    vad_sample_rate: int | None = Field(default=None, gt=0, multiple_of=8000, le=16000)
    vad_threshold: float | None = Field(default=None, ge=0, le=1)
    language: str | None = None

    @classmethod
    def from_overrides(cls, stt: SpeechOverride, tts: SpeechOverride, vad: SpeechOverride) -> "VoiceSessionQuery":
        return cls.model_validate({
            "stt_provider_name": stt.provider, "stt_model": stt.model, "stt_language": stt.language,
            "tts_provider_name": tts.provider, "tts_model": tts.model, "tts_voice": tts.voice,
            "tts_sample_rate": tts.sample_rate, "tts_response_format": tts.response_format,
            "tts_language": tts.language, "vad_provider_name": vad.provider,
            "vad_sample_rate": vad.sample_rate, "vad_threshold": vad.threshold,
        })

    def as_query(self) -> dict[str, str]:
        return {key: str(value) for key, value in model_json_object(self, exclude_none=True).items() if value != ""}

    def overrides(self) -> tuple[SpeechOverride, SpeechOverride, SpeechOverride]:
        return (
            SpeechOverride(provider=self.stt_provider_name, model=self.stt_model, language=self.stt_language or self.language),
            SpeechOverride(
                provider=self.tts_provider_name, model=self.tts_model, voice=self.tts_voice or None,
                sample_rate=self.tts_sample_rate, response_format=self.tts_response_format,
                language=self.tts_language or self.language,
            ),
            SpeechOverride(provider=self.vad_provider_name, sample_rate=self.vad_sample_rate, threshold=self.vad_threshold),
        )


__all__ = [
    "VoiceSessionQuery",
    "SpeechOverride",
    "SpeechOverrideProviderName",
    "SpeechProviderName",
    "VADProviderName",
    "SpeechResponseFormat",
]
