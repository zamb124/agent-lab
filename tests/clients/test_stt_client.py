"""Изолированные тесты STT-клиентов.

HTTP-клиенты используют локальный aiohttp-сервер.
"""

from __future__ import annotations

import io
import json
import wave

import pytest
from aiohttp import web

from core.clients.stt_client import (
    InferenceSTTClient,
    MockSTTClient,
    OpenAICompatibleSTTClient,
    STTTranscriptionResult,
)
from core.files.models import AudioTranscriptionStatus
from tests.fixtures.audio_bytes import minimal_wav_silence

from .conftest import FakeSpeechServer

pytestmark = pytest.mark.timeout(15)


def _silence() -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", ""))
        audio.writeframes(bytes(32000))
    return buffer.getvalue()


@pytest.mark.asyncio
async def test_inference_stt_client_returns_transcript(
    fake_speech_server: FakeSpeechServer, unique_id: str
) -> None:
    expected_text = f"Привет мир {unique_id}"
    expected_audio = _silence()

    async def _handler(request: web.Request) -> web.StreamResponse:
        form = await request.post()
        body = json.loads(form["metadata"])
        assert body.get("model") == "gigaam-v3-rnnt-ru"
        assert body.get("language") == "ru"
        assert form["file"].file.read() == expected_audio
        return web.json_response({"text": expected_text})

    fake_speech_server.route("POST", "/v1/audio/transcriptions", _handler)

    client = InferenceSTTClient(
        model="gigaam-v3-rnnt-ru",
        default_language="ru",
        timeout=10.0,
    )
    result = await client.transcribe_audio(
        audio_bytes=expected_audio,
        file_name=f"audio-{unique_id}.wav",
        content_type="audio/wav",
    )

    assert isinstance(result, STTTranscriptionResult)
    assert result.provider == "inference"
    assert result.status == AudioTranscriptionStatus.DONE
    assert result.text == expected_text
    assert result.language == "ru"
    assert len(fake_speech_server.requests) == 1


@pytest.mark.asyncio
async def test_inference_stt_client_empty_text_means_no_speech(
    fake_speech_server: FakeSpeechServer, unique_id: str
) -> None:
    """Ответ {text: \"\"} — валидный кейс (нет речи в сегменте), voice worker пропускает."""

    async def _handler(_: web.Request) -> web.StreamResponse:
        return web.json_response({"text": ""})

    fake_speech_server.route("POST", "/v1/audio/transcriptions", _handler)

    client = InferenceSTTClient(
        model="gigaam-v3-rnnt-ru",
        default_language="ru",
        timeout=10.0,
    )
    result = await client.transcribe_audio(
        audio_bytes=_silence(),
        file_name=f"audio-{unique_id}.wav",
        content_type="audio/wav",
    )
    assert result.text == ""
    assert result.provider == "inference"


@pytest.mark.asyncio
async def test_cloud_ru_stt_client_routes_without_supplier_key_and_returns_transcript(
    fake_speech_server: FakeSpeechServer, unique_id: str
) -> None:
    expected_text = f"Cloud {unique_id}"

    async def _handler(request: web.Request) -> web.StreamResponse:
        assert request.headers["Authorization"].startswith("Bearer ")
        assert "cloud-ru-token" not in request.headers["Authorization"]
        form = await request.post()
        assert form.get("language") == "ru"
        return web.json_response({"text": expected_text})

    fake_speech_server.route("POST", "/v1/audio/transcriptions", _handler)

    client = OpenAICompatibleSTTClient(
        byok=False,
        model="cloud-stt",
        response_format="json",
        temperature=0.0,
        default_language="ru",
        timeout=10.0,
    )
    result = await client.transcribe_audio(
        audio_bytes=minimal_wav_silence(duration_sec=1.0),
        file_name=f"audio-{unique_id}.wav",
        content_type="audio/wav",
    )

    assert result.provider == "cloud_ru"
    assert result.text == expected_text


def test_inference_stt_client_validates_constructor() -> None:
    """Конструкторные ValueError при пустых обязательных полях."""
    with pytest.raises(ValueError, match="model"):
        InferenceSTTClient(
            model="", default_language="ru", timeout=1.0
        )
    with pytest.raises(ValueError, match="language"):
        InferenceSTTClient(
            model="m", default_language="", timeout=1.0
        )
    with pytest.raises(ValueError, match="timeout"):
        InferenceSTTClient(
            model="m", default_language="ru", timeout=0.0
        )


@pytest.mark.asyncio
async def test_mock_stt_client_returns_configured_transcript(unique_id: str) -> None:
    """MockSTTClient возвращает заданный текст и явно валидирует входы."""
    expected_text = f"Тестовая транскрипция {unique_id}"
    client = MockSTTClient(transcript_text=expected_text)
    result = await client.transcribe_audio(
        audio_bytes=b"\x00",
        file_name=f"audio-{unique_id}.wav",
        content_type="audio/wav",
    )
    assert result.provider == "mock"
    assert result.status == AudioTranscriptionStatus.DONE
    assert result.text == expected_text


def test_mock_stt_client_rejects_empty_transcript_text() -> None:
    with pytest.raises(ValueError, match="transcript_text"):
        MockSTTClient(transcript_text="")
