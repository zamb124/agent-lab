"""Синтез речи. Для вызовов приложений используется `core.ai.runtime`.

`core.clients.tts_streaming.BatchBackedTTSStreamer` делит текст на фразы.
`PronunciationAwareTTSClient` применяет правила произношения перед вызовом поставщика.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, override

from httpx2 import Response
from pydantic import BaseModel, Field

from core.ai.inference import invoke
from core.ai.provider_error import RouterBillingError, router_billing_error
from core.clients.speech_provider_catalog import INFERENCE_TTS_FORMATS, TTS_MIME_BY_FORMAT
from core.clients.tts_pronunciation.pipeline import get_tts_text_pipeline
from core.files.media.pcm_to_wav import pcm_s16le_mono_to_wav
from core.logging import get_logger
from core.tracing.operation_span import traced_operation
from core.types import JsonObject
from core.utils.text_sanitize import sanitize_text_for_speech_backend

if TYPE_CHECKING:
    from core.clients.tts_pronunciation.models import CompiledPronunciation
    from core.config.models import (
        TTSProvidersConfig,
    )


logger = get_logger(__name__)


def _sanitize_tts_voice_id(voice: str | None) -> str | None:
    """Идентификатор голоса не проходит через streamer; чистим здесь перед HTTP."""
    if voice is None:
        return None
    cleaned = sanitize_text_for_speech_backend(voice)
    if cleaned == "":
        raise ValueError("TTS: empty voice after Unicode normalization.")
    return cleaned


def _tts_upstream_error_summary(response: Response) -> str:
    attempt = response.headers.get("x-linnex-attempt", "")
    if len(attempt) == 32 and all(c in "0123456789abcdef" for c in attempt):
        return f"Router HTTP {response.status_code}, attempt {attempt}"
    return f"Router HTTP {response.status_code}"


class TTSInferenceHttpError(Exception):
    """Ответ провайдера ``inference`` на ``POST /v1/audio/speech`` с ``status >= 400``."""

    def __init__(
        self, *, status_code: int, detail: str, url: str, billing_error: RouterBillingError | None = None,
    ) -> None:
        self.billing_error: RouterBillingError | None = billing_error
        self.status_code: int = status_code
        self.detail: str = detail
        self.url: str = url
        super().__init__(f"TTS inference HTTP {status_code} for {url!r}: {detail}")


class TTSResult(BaseModel):
    """Единый DTO результата синтеза речи."""

    provider: str = Field(description="Идентификатор TTS провайдера.")
    audio_bytes: bytes = Field(description="Сырой аудиопоток.")
    mime_type: str = Field(description="MIME-тип аудио (`audio/wav`, `audio/mpeg`, ...).")
    sample_rate: int = Field(gt=0, description="Частота дискретизации (Гц).")
    response_format: str = Field(
        description="Формат, запрошенный у провайдера (`wav`, `mp3`, ...)."
    )
    voice: str | None = Field(
        default=None, description="Имя голоса, использованного для синтеза."
    )
    model: str | None = Field(
        default=None, description="Имя модели TTS у провайдера."
    )

    def __len__(self) -> int:
        return len(self.audio_bytes)


class BaseTTSClient(ABC):
    """Базовый интерфейс TTS-клиента (batch синтез одного фрагмента)."""

    @abstractmethod
    async def synthesize(
        self,
        *,
        text: str,
        voice: str | None = None,
        response_format: str | None = None,
        sample_rate: int | None = None,
    ) -> TTSResult:
        """Синтезировать `text` и вернуть TTSResult."""


class InferenceTTSClient(BaseTTSClient):
    """Provider-inference TTS клиент (OpenAI-совместимый /v1/audio/speech)."""

    def __init__(
        self,
        *,
        model: str,
        default_voice: str | None,
        default_response_format: str,
        default_sample_rate: int,
        timeout: float,
    ) -> None:
        if model == "":
            raise ValueError("TTS inference model cannot be empty.")
        if default_response_format == "":
            raise ValueError("TTS inference response_format cannot be empty.")
        if default_sample_rate <= 0:
            raise ValueError("TTS inference sample_rate must be greater than 0.")
        if timeout <= 0:
            raise ValueError("TTS inference timeout must be greater than 0.")

        self._model: str = model
        self._default_voice: str | None = default_voice
        self._default_format: str = default_response_format
        self._default_sample_rate: int = default_sample_rate
        self._timeout: float = timeout

    @override
    async def synthesize(
        self,
        *,
        text: str,
        voice: str | None = None,
        response_format: str | None = None,
        sample_rate: int | None = None,
    ) -> TTSResult:
        text = sanitize_text_for_speech_backend(text)
        if text == "":
            raise ValueError("TTS inference: text is empty.")
        chosen_voice = _sanitize_tts_voice_id(voice or self._default_voice)
        chosen_format = response_format or self._default_format
        chosen_sample_rate = sample_rate or self._default_sample_rate
        if chosen_format not in INFERENCE_TTS_FORMATS:
            allowed_formats = ", ".join(sorted(INFERENCE_TTS_FORMATS))
            raise ValueError(
                f"TTS inference: unknown response_format={chosen_format!r} (allowed: {allowed_formats})"
            )

        payload: JsonObject = {
            "model": self._model,
            "input": text,
            "response_format": chosen_format,
        }
        if chosen_voice:
            payload["voice"] = chosen_voice
        if chosen_sample_rate:
            payload["sample_rate"] = chosen_sample_rate

        response = await invoke("audio/speech", payload, timeout=self._timeout)
        if response.is_error:
            detail = _tts_upstream_error_summary(response)
            logger.warning(
                "clients.inference_tts",
                status=response.status_code,
                url=str(response.request.url),
                detail=detail,
                content_type=response.headers.get('content-type'),
                body_len=len(response.content),
            )
            raise TTSInferenceHttpError(
                status_code=response.status_code,
                detail=detail,
                url=str(response.request.url),
                billing_error=router_billing_error(response),
            ) from None

        return TTSResult(
            provider="inference",
            audio_bytes=response.content,
            mime_type=TTS_MIME_BY_FORMAT[chosen_format],
            sample_rate=chosen_sample_rate,
            response_format=chosen_format,
            voice=chosen_voice,
            model=self._model,
        )


class OpenAICompatibleTTSClient(BaseTTSClient):
    """Внешний TTS клиент (OpenAI-совместимый /v1/audio/speech)."""

    def __init__(
        self,
        *,
        byok: bool,
        provider: str = "cloud_ru",
        model: str,
        default_voice: str | None,
        default_response_format: str,
        default_sample_rate: int,
        timeout: float,
    ) -> None:
        if model == "":
            raise ValueError("TTS model cannot be empty.")
        if default_voice == "":
            raise ValueError("TTS voice cannot be empty.")
        if default_response_format == "":
            raise ValueError("TTS response_format cannot be empty.")
        if default_sample_rate <= 0:
            raise ValueError("TTS sample_rate must be greater than 0.")
        if timeout <= 0:
            raise ValueError("TTS timeout must be greater than 0.")

        self._byok: bool = byok
        self._provider: str = provider
        self._model: str = model
        self._default_voice: str | None = default_voice
        self._default_format: str = default_response_format
        self._default_sample_rate: int = default_sample_rate
        self._timeout: float = timeout

    @override
    async def synthesize(
        self,
        *,
        text: str,
        voice: str | None = None,
        response_format: str | None = None,
        sample_rate: int | None = None,
    ) -> TTSResult:
        text = sanitize_text_for_speech_backend(text)
        if text == "":
            raise ValueError("TTS: text is empty.")
        chosen_voice = _sanitize_tts_voice_id(voice or self._default_voice)
        if chosen_voice is None:
            raise ValueError("TTS: voice is not set.")
        chosen_format = response_format or self._default_format
        chosen_sample_rate = sample_rate or self._default_sample_rate
        if chosen_format not in TTS_MIME_BY_FORMAT:
            raise ValueError(
                f"TTS: unknown response_format={chosen_format!r}"
            )

        payload: JsonObject = {
            "model": self._model,
            "input": text,
            "voice": chosen_voice,
            "response_format": chosen_format,
        }
        response = await invoke("audio/speech", payload, timeout=self._timeout, provider=self._provider, byok=self._byok)
        _ = response.raise_for_status()

        return TTSResult(
            provider=self._provider,
            audio_bytes=response.content,
            mime_type=TTS_MIME_BY_FORMAT[chosen_format],
            sample_rate=chosen_sample_rate,
            response_format=chosen_format,
            voice=chosen_voice,
            model=self._model,
        )


class MockTTSClient(BaseTTSClient):
    """TTS клиент для тестов: короткий валидный WAV (ненулевой PCM s16le mono)."""

    @override
    async def synthesize(
        self,
        *,
        text: str,
        voice: str | None = None,
        response_format: str | None = None,
        sample_rate: int | None = None,
    ) -> TTSResult:
        text = sanitize_text_for_speech_backend(text)
        if text == "":
            raise ValueError("TTS mock: text is empty.")
        chosen_format = response_format or "wav"
        chosen_sample_rate = sample_rate or 8000
        resolved_voice = _sanitize_tts_voice_id(voice)
        stub_pcm = b"\x01\x00" * max(80, chosen_sample_rate // 50)
        audio_bytes = pcm_s16le_mono_to_wav(stub_pcm, sample_rate=chosen_sample_rate)
        return TTSResult(
            provider="mock",
            audio_bytes=audio_bytes,
            mime_type=TTS_MIME_BY_FORMAT.get(chosen_format, "audio/wav"),
            sample_rate=chosen_sample_rate,
            response_format=chosen_format,
            voice=resolved_voice,
            model="mock",
        )


class PronunciationAwareTTSClient(BaseTTSClient):
    """Декоратор-обёртка поверх ``BaseTTSClient``: применяет text-shaping pipeline.

    Создаётся в ``voice_resolver.get_tts_client`` для всех провайдеров.
    Является **единственным** местом вызова ``TtsTextPipeline.transform`` —
    CI ``scripts/gates/voice/tts_pipeline_single_apply.py`` проверяет это.

    ``provider_name`` используется для фильтрации правил по capabilities matrix
    (например stress-маркеры не применяются для ``cloud_ru``).
    """

    def __init__(
        self,
        delegate: BaseTTSClient,
        pronunciation: "CompiledPronunciation",
        *,
        provider_name: str,
        default_voice: str | None = None,
        default_language: str | None = None,
    ) -> None:
        self._delegate: BaseTTSClient = delegate
        self._pronunciation: CompiledPronunciation = pronunciation
        self._provider_name: str = provider_name
        self._default_voice: str | None = default_voice
        self._default_language: str | None = default_language

    @override
    async def synthesize(
        self,
        *,
        text: str,
        voice: str | None = None,
        response_format: str | None = None,
        sample_rate: int | None = None,
    ) -> TTSResult:
        pipeline = get_tts_text_pipeline()
        original_len = len(text)
        transformed = pipeline.transform(
            text,
            pronunciation=self._pronunciation,
            provider=self._provider_name,
            voice=voice or self._default_voice,
            language=self._default_language,
        )

        if transformed != text:
            async with traced_operation(
                "voice.tts.pronunciation.transform",
                operation_category="voice",
                extra_attributes={
                    "tts.provider": self._provider_name,
                    "tts.voice": voice or self._default_voice or "",
                    "tts.language": self._default_language or "",
                    "tts.pronunciation.original_len": original_len,
                    "tts.pronunciation.transformed_len": len(transformed),
                },
            ):
                pass

        return await self._delegate.synthesize(
            text=transformed,
            voice=voice,
            response_format=response_format,
            sample_rate=sample_rate,
        )


class TTSClientFactory:
    """Фабрика TTS клиентов для voice_resolver."""

    @staticmethod
    def create_for_voice(
        *,
        cfg: "TTSProvidersConfig",
        provider_name: str,
        model: str | None,
        default_voice: str | None,
        default_response_format: str | None,
        default_sample_rate: int | None,
        timeout_s: float | None,
        byok: bool = False,
    ) -> BaseTTSClient:
        """Router resolves the endpoint and the secret. Clients only carry payer intent."""
        if provider_name == "":
            raise ValueError("TTS provider is not set after tier resolve.")


        if provider_name == "inference":
            backend = cfg.inference
            if not backend.enabled:
                raise ValueError(
                    "TTS provider `inference` is disabled in `voice.tts.inference.enabled`."
                )
            chosen_model = model or (cfg.default_model if cfg.provider == provider_name else None)
            if not chosen_model:
                raise ValueError(
                    "TTS inference: model is set neither in override nor in "
                    + "`voice.tts.default_model`."
                )
            return InferenceTTSClient(
                model=chosen_model,
                default_voice=default_voice,
                default_response_format=(
                    default_response_format or cfg.default_response_format
                ),
                default_sample_rate=default_sample_rate or cfg.default_sample_rate,
                timeout=timeout_s if timeout_s is not None else backend.timeout_s,
            )
        if provider_name.startswith("custom:"):
            if not byok or not model:
                raise ValueError("Custom speech requires a company connection and a model")
            if not default_response_format or not default_sample_rate:
                raise ValueError("Custom speech synthesis requires a format and sample rate")
            return OpenAICompatibleTTSClient(
                provider=provider_name, byok=True, model=model, default_voice=default_voice,
                default_response_format=default_response_format, default_sample_rate=default_sample_rate,
                timeout=timeout_s or cfg.inference.timeout_s,
            )
        if provider_name == "cloud_ru":
            backend = cfg.cloud_ru
            if not backend.enabled:
                raise ValueError("TTS cloud_ru is disabled in configuration.")
            return OpenAICompatibleTTSClient(
                byok=byok,
                model=model or backend.model,
                default_voice=default_voice or backend.voice,
                default_response_format=(
                    default_response_format or backend.response_format
                ),
                default_sample_rate=default_sample_rate or backend.sample_rate,
                timeout=timeout_s if timeout_s is not None else backend.timeout_s,
            )
        if provider_name == "mock":
            return MockTTSClient()

        raise ValueError(f"Unknown TTS provider: {provider_name!r}")


__all__ = [
    "BaseTTSClient",
    "TTSResult",
    "TTSInferenceHttpError",
    "InferenceTTSClient",
    "OpenAICompatibleTTSClient",
    "MockTTSClient",
    "PronunciationAwareTTSClient",
    "TTSClientFactory",
]
