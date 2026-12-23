"""Распознавание речи. Прикладные вызовы проходят через `core.ai.runtime`.

В сеансе Voice адаптер `StreamingSTTProvider` собирает PCM по границам VAD.
"""

import json
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, override

from pydantic import BaseModel, Field

from core.ai.inference import invoke
from core.files.models import AudioTranscriptionStatus
from core.http import http_header_text
from core.logging import get_logger
from core.types import (
    JsonArray,
    JsonObject,
    JsonValue,
    parse_json_value,
    require_json_array,
    require_json_object,
)

if TYPE_CHECKING:
    from core.config.models import (
        CloudRuSTTConfig,
        STTProvidersConfig,
    )


logger = get_logger(__name__)


def _extract_transcript_from_json_payload(payload: JsonValue) -> str | None:
    """Достаёт транскрипт из JSON-ответа STT в разных форматах."""
    if isinstance(payload, str):
        text = payload.strip()
        return text if text != "" else None
    if isinstance(payload, dict):
        payload_object: JsonObject = require_json_object(payload, "stt.payload")
        direct_keys = ("text", "transcript", "transcription")
        for key in direct_keys:
            if key in payload_object:
                found = _extract_transcript_from_json_payload(payload_object[key])
                if found is not None:
                    return found
        error_keys = ("error", "errors", "error_message", "exception")
        if any(key in payload_object for key in error_keys):
            return None
        container_keys = (
            "result",
            "data",
            "message",
            "output",
            "content",
            "segments",
            "alternatives",
            "choices",
            "chunks",
            "hypotheses",
            "items",
        )
        for key in container_keys:
            if key in payload_object:
                found = _extract_transcript_from_json_payload(payload_object[key])
                if found is not None:
                    return found
        for key, value in payload_object.items():
            if key in error_keys:
                continue
            if isinstance(value, dict) or isinstance(value, list):
                found = _extract_transcript_from_json_payload(value)
                if found is not None:
                    return found
        return None
    if isinstance(payload, list):
        payload_array: JsonArray = require_json_array(payload, "stt.payload")
        for item in payload_array:
            found = _extract_transcript_from_json_payload(item)
            if found is not None:
                return found
        return None
    return None


def _short_json(value: JsonValue, *, limit: int = 1200) -> str:
    serialized = json.dumps(value, ensure_ascii=False)
    if len(serialized) <= limit:
        return serialized
    return serialized[:limit] + "...(truncated)"


def _raise_if_stt_error_body(body_json: JsonValue) -> None:
    """Ответ Whisper/OpenAI-совместимого API в JSON может быть 2xx с `error`."""
    if not isinstance(body_json, dict):
        return
    body_object: JsonObject = require_json_object(body_json, "stt.error_body")
    err_raw = body_object.get("error")
    if err_raw is None:
        return
    if isinstance(err_raw, str):
        msg = err_raw.strip()
        if msg != "":
            raise ValueError(f"STT returned an API error: {msg}")
        return
    if isinstance(err_raw, dict):
        err_object: JsonObject = require_json_object(err_raw, "stt.error_body.error")
        parts: list[str] = []
        message = err_object.get("message")
        if isinstance(message, str) and message.strip() != "":
            parts.append(message.strip())
        typ = err_object.get("type")
        if isinstance(typ, str) and typ.strip() != "":
            parts.append(f"type={typ.strip()}")
        code = err_object.get("code")
        if code is not None and str(code).strip() != "":
            parts.append(f"code={code}")
        if parts:
            raise ValueError("STT returned an API error: " + "; ".join(parts))


def _looks_like_stt_error_text(text: str) -> bool:
    normalized = text.strip().lower()
    if normalized == "":
        return False
    if normalized.startswith("error opening <_io.bytesio object>"):
        return True
    if normalized.startswith("error:") or normalized.startswith("error "):
        return True
    error_markers = (
        "format not recognised",
        "invalid data found when processing input",
        "moov atom not found",
        "ffmpeg error",
    )
    for marker in error_markers:
        if marker in normalized:
            return True
    return False


class BaseSTTClient(ABC):
    """Базовый интерфейс STT клиента."""

    @abstractmethod
    async def transcribe_audio(
        self,
        *,
        audio_bytes: bytes,
        file_name: str,
        content_type: str,
        language: str | None = None,
    ) -> "STTTranscriptionResult":
        """
        Возвращает нормализованный результат транскрипции аудио.

        ``content_type`` — платформенный MIME-тип файла (``audio/wav``,
        ``audio/mpeg``, ...). Маппится в `multipart/form-data` параметр
        ``Content-Type`` (бывший ``mime_type``) только на границе с
        внешним STT-провайдером.
        """


class STTTranscriptionResult(BaseModel):
    """Единый нормализованный DTO результата STT."""

    provider: str = Field(description="Идентификатор STT провайдера.")
    status: AudioTranscriptionStatus = Field(
        description="Статус обработки транскрипции."
    )
    text: str = Field(description="Распознанный текст.")
    error: str | None = Field(
        default=None,
        description="Ошибка обработки транскрипции.",
    )
    language: str | None = Field(
        default=None,
        description="Язык, использованный для распознавания.",
    )


class OpenAICompatibleSTTClient(BaseSTTClient):
    """Распознавание через Router на внешнем OpenAI-совместимом подключении."""

    def __init__(
        self,
        *,
        byok: bool,
        provider: str = "cloud_ru",
        model: str,
        response_format: str,
        temperature: float,
        default_language: str,
        timeout: float,
    ) -> None:
        if model == "":
            raise ValueError("STT model cannot be empty.")
        if response_format == "":
            raise ValueError("STT response_format cannot be empty.")
        if default_language == "":
            raise ValueError("STT language cannot be empty.")
        if timeout <= 0:
            raise ValueError("STT timeout must be greater than 0.")

        self._byok: bool = byok
        self._provider: str = provider
        self._model: str = model
        self._response_format: str = response_format
        self._temperature: float = temperature
        self._default_language: str = default_language
        self._timeout: float = timeout

    @override
    async def transcribe_audio(
        self,
        *,
        audio_bytes: bytes,
        file_name: str,
        content_type: str,
        language: str | None = None,
    ) -> STTTranscriptionResult:
        if not audio_bytes:
            raise ValueError("audio_bytes cannot be empty.")
        if file_name == "":
            raise ValueError("file_name cannot be empty.")
        if content_type == "":
            raise ValueError("content_type cannot be empty.")

        selected_language = language or self._default_language
        if selected_language == "":
            raise ValueError("language cannot be empty.")

        payload: JsonObject = {
            "model": self._model,
            "response_format": self._response_format,
            "temperature": str(self._temperature),
            "language": selected_language,
        }
        response = await invoke(
            "audio/transcriptions", payload, timeout=self._timeout, audio=audio_bytes,
            provider=self._provider, byok=self._byok, file_name=file_name, content_type=content_type,
        )
        _ = response.raise_for_status()

        content_type_header = http_header_text(response.headers, "content-type")
        content_type = "" if content_type_header is None else content_type_header
        body_text = response.text.strip()
        if "application/json" in content_type:
            body_json = parse_json_value(response.content, "stt.response")
            _raise_if_stt_error_body(body_json)
            transcript = _extract_transcript_from_json_payload(body_json)
            if transcript is None:
                message = (
                    "STT вернул пустую транскрипцию. "
                    + f"content_type={content_type}; payload={_short_json(body_json)}"
                )
                raise ValueError(
                    message
                )
            return STTTranscriptionResult(
                provider=self._provider,
                status=AudioTranscriptionStatus.DONE,
                text=transcript,
                language=selected_language,
            )

        if body_text.startswith("{") and body_text.endswith("}"):
            body_json = parse_json_value(body_text, "stt.response")
            _raise_if_stt_error_body(body_json)
            transcript = _extract_transcript_from_json_payload(body_json)
            if transcript is None:
                message = (
                    "STT вернул пустую транскрипцию (json-string body). "
                    + f"payload={_short_json(body_json)}"
                )
                raise ValueError(
                    message
                )
            return STTTranscriptionResult(
                provider=self._provider,
                status=AudioTranscriptionStatus.DONE,
                text=transcript,
                language=selected_language,
            )

        if body_text.startswith("[") and body_text.endswith("]"):
            body_json = parse_json_value(body_text, "stt.response")
            transcript = _extract_transcript_from_json_payload(body_json)
            if transcript is None:
                message = (
                    "STT вернул пустую транскрипцию (json-array body). "
                    + f"payload={_short_json(body_json)}"
                )
                raise ValueError(
                    message
                )
            return STTTranscriptionResult(
                provider=self._provider,
                status=AudioTranscriptionStatus.DONE,
                text=transcript,
                language=selected_language,
            )

        if body_text == "":
            raise ValueError("STT returned an empty response.")
        if _looks_like_stt_error_text(body_text):
            message = (
                "STT вернул текст ошибки вместо транскрипции: "
                + f"{body_text[:300]}"
            )
            raise ValueError(
                message
            )
        return STTTranscriptionResult(
            provider=self._provider,
            status=AudioTranscriptionStatus.DONE,
            text=body_text,
            language=selected_language,
        )


class MockSTTClient(BaseSTTClient):
    """STT клиент для тестового окружения."""

    def __init__(self, *, transcript_text: str) -> None:
        if transcript_text == "":
            raise ValueError("STT mock transcript_text cannot be empty.")
        self._transcript_text: str = transcript_text

    @override
    async def transcribe_audio(
        self,
        *,
        audio_bytes: bytes,
        file_name: str,
        content_type: str,
        language: str | None = None,
    ) -> STTTranscriptionResult:
        if not audio_bytes:
            raise ValueError("audio_bytes cannot be empty.")
        if file_name == "":
            raise ValueError("file_name cannot be empty.")
        if content_type == "":
            raise ValueError("content_type cannot be empty.")
        return STTTranscriptionResult(
            provider="mock",
            status=AudioTranscriptionStatus.DONE,
            text=self._transcript_text,
            language=language,
        )


class InferenceSTTClient(BaseSTTClient):
    """STT клиент `inference` (OpenAI-совместимый /v1/audio/transcriptions)."""

    def __init__(
        self,
        *,
        model: str,
        default_language: str,
        timeout: float,
    ) -> None:
        if model == "":
            raise ValueError("STT inference model cannot be empty.")
        if default_language == "":
            raise ValueError("STT inference language cannot be empty.")
        if timeout <= 0:
            raise ValueError("STT inference timeout must be greater than 0.")

        self._model: str = model
        self._default_language: str = default_language
        self._timeout: float = timeout

    @override
    async def transcribe_audio(
        self,
        *,
        audio_bytes: bytes,
        file_name: str,
        content_type: str,
        language: str | None = None,
    ) -> STTTranscriptionResult:
        if not audio_bytes:
            raise ValueError("audio_bytes cannot be empty.")
        if file_name == "":
            raise ValueError("file_name cannot be empty.")
        if content_type == "":
            raise ValueError("content_type cannot be empty.")

        selected_language = language or self._default_language
        if selected_language == "":
            raise ValueError("language cannot be empty.")

        payload: JsonObject = {
            "model": self._model,
            "language": selected_language,
        }

        response = await invoke("audio/transcriptions", payload, timeout=self._timeout, audio=audio_bytes)
        _ = response.raise_for_status()

        body_json = parse_json_value(response.content, "stt.inference.response")
        if isinstance(body_json, dict):
            body_object = require_json_object(body_json, "stt.inference.response")
            _raise_if_stt_error_body(body_object)
            raw_text = body_object.get("text")
            if raw_text == "":
                return STTTranscriptionResult(
                    provider="inference",
                    status=AudioTranscriptionStatus.DONE,
                    text="",
                    language=selected_language,
                )

        transcript = _extract_transcript_from_json_payload(body_json)
        if transcript is None:
            message = (
                "STT inference вернул пустую транскрипцию. "
                + f"payload={_short_json(body_json)}"
            )
            raise ValueError(
                message
            )
        return STTTranscriptionResult(
            provider="inference",
            status=AudioTranscriptionStatus.DONE,
            text=transcript,
            language=selected_language,
        )


class STTClientFactory:
    """Фабрика STT клиентов для `voice_resolver`.

    `create_for_voice(...)` принимает уже резолвнутые параметры из
    tier-резолва (`SpeechOverride` → `ai_providers` →
    `settings.voice.stt`).
    """

    @staticmethod
    def create_for_voice(
        *,
        cfg: "STTProvidersConfig",
        provider_name: str,
        model: str | None,
        default_language: str | None,
        timeout_s: float | None,
        byok: bool = False,
    ) -> BaseSTTClient:
        """Router resolves the endpoint and the secret. Clients only carry payer intent."""
        if provider_name == "":
            raise ValueError("STT provider is not set after tier resolve.")
        language = default_language or cfg.default_language
        if language == "":
            raise ValueError("STT default_language is empty.")


        if provider_name == "inference":
            backend = cfg.inference
            if not backend.enabled:
                raise ValueError(
                    "STT provider `inference` is disabled in `voice.stt.inference.enabled`."
                )
            chosen_model = model or (cfg.default_model if cfg.provider == provider_name else None)
            if not chosen_model:
                message = (
                    "STT inference: model не задан ни в override, ни в "
                    + "`voice.stt.default_model`."
                )
                raise ValueError(
                    message
                )
            return InferenceSTTClient(
                model=chosen_model,
                default_language=language,
                timeout=timeout_s if timeout_s is not None else backend.timeout_s,
            )
        if provider_name.startswith("custom:"):
            if not byok or not model:
                raise ValueError("Custom speech requires a company connection and a model")
            return OpenAICompatibleSTTClient(
                provider=provider_name, byok=True, model=model, response_format="json",
                temperature=0.0, default_language=language, timeout=timeout_s or cfg.inference.timeout_s,
            )
        if provider_name == "cloud_ru":
            backend = cfg.cloud_ru
            return STTClientFactory._build_cloud_ru(backend.model_copy(update={
                "model": model or backend.model,
                "language": default_language or backend.language,
                "timeout": timeout_s if timeout_s is not None else backend.timeout,
            }), byok=byok)
        if provider_name == "mock":
            return MockSTTClient(transcript_text=cfg.mock_transcript_text)

        raise ValueError(f"Unknown STT provider: {provider_name!r}")

    @staticmethod
    def _build_cloud_ru(config: "CloudRuSTTConfig", *, byok: bool) -> "OpenAICompatibleSTTClient":
        if not config.enabled:
            raise ValueError("STT provider cloud_ru is disabled in configuration.")
        return OpenAICompatibleSTTClient(
            byok=byok,
            model=config.model,
            response_format=config.response_format,
            temperature=config.temperature,
            default_language=config.language,
            timeout=config.timeout,
        )
