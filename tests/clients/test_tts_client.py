"""Изолированные тесты TTS-клиентов.

HTTP-клиенты используют локальный aiohttp-сервер.
"""

from __future__ import annotations

from uuid import uuid4

import pytest
from aiohttp import web

from core.clients.tts_client import (
    InferenceTTSClient,
    MockTTSClient,
    OpenAICompatibleTTSClient,
    TTSInferenceHttpError,
    TTSResult,
)
from core.utils.text_sanitize import sanitize_text_for_speech_backend

from .conftest import FakeSpeechServer

pytestmark = pytest.mark.timeout(15)


def _wav_header(sample_rate: int = 24000) -> bytes:
    return (
        b"RIFF\x24\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00"
        + sample_rate.to_bytes(4, "little")
        + b"\x80>\x00\x00\x02\x00\x10\x00data\x00\x00\x00\x00"
    )


@pytest.mark.asyncio
async def test_inference_tts_client_returns_audio_bytes(
    fake_speech_server: FakeSpeechServer, unique_id: str
) -> None:
    expected_audio = _wav_header() + bytes(range(64))

    async def _handler(request: web.Request) -> web.StreamResponse:
        body = await request.json()
        assert body["model"] == "qwen3-tts-1.7b-customvoice-ru"
        assert body["input"] == f"hello {unique_id}"
        assert body["response_format"] == "wav"
        assert body["voice"] == "alloy"
        return web.Response(body=expected_audio, content_type="audio/wav")

    fake_speech_server.route("POST", "/v1/audio/speech", _handler)

    client = InferenceTTSClient(
        model="qwen3-tts-1.7b-customvoice-ru",
        default_voice="alloy",
        default_response_format="wav",
        default_sample_rate=24000,
        timeout=10.0,
    )
    result = await client.synthesize(text=f"hello {unique_id}")

    assert isinstance(result, TTSResult)
    assert result.provider == "inference"
    assert result.audio_bytes == expected_audio
    assert result.mime_type == "audio/wav"
    assert result.sample_rate == 24000
    assert result.response_format == "wav"
    assert result.voice == "alloy"
    assert result.model == "qwen3-tts-1.7b-customvoice-ru"


@pytest.mark.asyncio
async def test_inference_tts_client_sends_utf16_sanitized_input(
    fake_speech_server: FakeSpeechServer,
) -> None:
    captured: dict[str, str] = {}

    async def _handler(request: web.Request) -> web.StreamResponse:
        body = await request.json()
        captured["input"] = body["input"]
        return web.Response(body=_wav_header(), content_type="audio/wav")

    fake_speech_server.route("POST", "/v1/audio/speech", _handler)

    raw = "a" + chr(0xD800) + "b"
    client = InferenceTTSClient(
        model="qwen3-tts-1.7b-customvoice-ru",
        default_voice="alloy",
        default_response_format="wav",
        default_sample_rate=24000,
        timeout=10.0,
    )
    await client.synthesize(text=raw)
    assert captured["input"] == sanitize_text_for_speech_backend(raw)


@pytest.mark.asyncio
async def test_inference_tts_client_sanitizes_voice_in_payload(
    fake_speech_server: FakeSpeechServer,
) -> None:
    captured: dict[str, str] = {}

    async def _handler(request: web.Request) -> web.StreamResponse:
        body = await request.json()
        captured["voice"] = body["voice"]
        return web.Response(body=_wav_header(), content_type="audio/wav")

    fake_speech_server.route("POST", "/v1/audio/speech", _handler)

    client = InferenceTTSClient(
        model="qwen3-tts-1.7b-customvoice-ru",
        default_voice="alloy\u200b",
        default_response_format="wav",
        default_sample_rate=24000,
        timeout=10.0,
    )
    await client.synthesize(text="hello")
    assert captured["voice"] == "alloy"
    assert "\u200b" not in captured["voice"]


@pytest.mark.asyncio
async def test_inference_tts_client_http_error_redacts_upstream_detail(
    fake_speech_server: FakeSpeechServer, unique_id: str
) -> None:
    async def _handler(request: web.Request) -> web.StreamResponse:
        assert (await request.json())["model"] == "qwen3-tts-1.7b-customvoice-ru"
        return web.json_response({"detail": f"tts-fail-{unique_id}"}, status=500)

    fake_speech_server.route("POST", "/v1/audio/speech", _handler)

    client = InferenceTTSClient(
        model="qwen3-tts-1.7b-customvoice-ru",
        default_voice="alloy",
        default_response_format="wav",
        default_sample_rate=24000,
        timeout=10.0,
    )
    with pytest.raises(TTSInferenceHttpError, match="Router HTTP 500") as excinfo:
        await client.synthesize(text=f"hello {unique_id}")
    assert excinfo.value.status_code == 500
    assert unique_id not in str(excinfo.value)


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "code", "matches", "expected"), [
    (402, "insufficient_balance", True, "billing_balance_blocked"),
    (402, "company_budget_exceeded", True, "billing_limit_exceeded"),
    (402, "project_daily_limit_exceeded", True, "billing_limit_exceeded"),
    (402, "key_daily_limit_exceeded", True, "billing_limit_exceeded"),
    (402, "provider_balance", True, None),
    (402, "insufficient_balance", False, None),
    (403, "insufficient_balance", True, None),
])
async def test_tts_preserves_only_correlated_router_billing_errors(
    fake_speech_server: FakeSpeechServer, unique_id: str, status: int, code: str, matches: bool, expected: str | None,
) -> None:
    request_id = str(uuid4())

    async def handler(request: web.Request) -> web.StreamResponse:
        await request.read()
        return web.json_response(
            {"error": {"code": code, "message": unique_id}, "request_id": request_id},
            headers={"x-request-id": request_id if matches else str(uuid4())}, status=status,
        )

    fake_speech_server.route("POST", "/v1/audio/speech", handler)
    client = InferenceTTSClient(
        model="qwen3-tts-1.7b-customvoice-ru", default_voice="alloy",
        default_response_format="wav", default_sample_rate=24000, timeout=10,
    )
    with pytest.raises(TTSInferenceHttpError) as failure:
        await client.synthesize(text="hello")
    assert failure.value.billing_error == expected
    assert unique_id not in str(failure.value)


@pytest.mark.asyncio
async def test_inference_tts_client_platform_internal_error_includes_attempt(
    fake_speech_server: FakeSpeechServer, unique_id: str
) -> None:
    async def _handler(request: web.Request) -> web.StreamResponse:
        _ = await request.json()
        return web.json_response(
            {"detail": "Internal Server Error", "code": "internal_error"},
            headers={"x-linnex-attempt": "a"*32},
            status=500,
        )

    fake_speech_server.route("POST", "/v1/audio/speech", _handler)

    client = InferenceTTSClient(
        model="qwen3-tts-1.7b-customvoice-ru",
        default_voice="alloy",
        default_response_format="wav",
        default_sample_rate=24000,
        timeout=10.0,
    )
    with pytest.raises(TTSInferenceHttpError, match="attempt " + "a"*32):
        await client.synthesize(text=f"hello {unique_id}")


@pytest.mark.asyncio
async def test_cloud_ru_tts_client_routes_without_supplier_key_and_returns_bytes(
    fake_speech_server: FakeSpeechServer, unique_id: str
) -> None:
    expected_audio = b"\xfa\xce" + unique_id.encode()

    async def _handler(request: web.Request) -> web.StreamResponse:
        assert request.headers["Authorization"].startswith("Bearer ")
        assert "cloud-ru-token" not in request.headers["Authorization"]
        body = await request.json()
        assert body["voice"] == "alloy"
        assert body["model"] == "openai/tts-1"
        assert body["response_format"] == "mp3"
        return web.Response(body=expected_audio, content_type="audio/mpeg")

    fake_speech_server.route("POST", "/v1/audio/speech", _handler)

    client = OpenAICompatibleTTSClient(
        byok=False,
        model="openai/tts-1",
        default_voice="alloy",
        default_response_format="mp3",
        default_sample_rate=24000,
        timeout=10.0,
    )
    result = await client.synthesize(text=f"привет {unique_id}")

    assert result.provider == "cloud_ru"
    assert result.audio_bytes == expected_audio
    assert result.mime_type == "audio/mpeg"
    assert result.response_format == "mp3"


def test_inference_tts_client_constructor_validation() -> None:
    with pytest.raises(ValueError, match="model"):
        InferenceTTSClient(
            model="", default_voice=None,
            default_response_format="wav", default_sample_rate=24000, timeout=1.0,
        )
    with pytest.raises(ValueError, match="response_format"):
        InferenceTTSClient(
            model="m", default_voice=None,
            default_response_format="", default_sample_rate=24000, timeout=1.0,
        )
    with pytest.raises(ValueError, match="sample_rate"):
        InferenceTTSClient(
            model="m", default_voice=None,
            default_response_format="wav", default_sample_rate=0, timeout=1.0,
        )
    with pytest.raises(ValueError, match="timeout"):
        InferenceTTSClient(
            model="m", default_voice=None,
            default_response_format="wav", default_sample_rate=24000, timeout=0.0,
        )


@pytest.mark.asyncio
async def test_inference_tts_client_rejects_empty_text(
    fake_speech_server: FakeSpeechServer,
) -> None:
    client = InferenceTTSClient(
        model="m", default_voice=None,
        default_response_format="wav", default_sample_rate=24000, timeout=10.0,
    )
    with pytest.raises(ValueError, match="text is empty"):
        await client.synthesize(text="")


@pytest.mark.asyncio
async def test_mock_tts_client_returns_wav_header(unique_id: str) -> None:
    client = MockTTSClient()
    result = await client.synthesize(text=f"hello {unique_id}")
    assert result.provider == "mock"
    assert result.audio_bytes.startswith(b"RIFF")
    assert result.mime_type == "audio/wav"


@pytest.mark.asyncio
async def test_mock_tts_client_rejects_empty_text() -> None:
    client = MockTTSClient()
    with pytest.raises(ValueError, match="text is empty"):
        await client.synthesize(text="")
