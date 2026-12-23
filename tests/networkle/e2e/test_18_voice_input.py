"""Batch STT through Voice for an isolated company using the test deployment profile."""

import pytest
from httpx2 import AsyncClient

from apps.frontend.di import FrontendDi
from core.config import get_settings
from tests.fixtures.audio_bytes import minimal_wav_silence
from tests.fixtures.auth import seed_principal


@pytest.fixture
async def speech_headers(frontend_di: FrontendDi, unique_id: str) -> dict[str, str]:
    return (await seed_principal(frontend_di, unique_id=unique_id)).headers


class TestVoiceTranscribe:
    @pytest.mark.parametrize("language", [None, "ru"])
    async def test_transcribe_audio(
        self, voice_client: AsyncClient, speech_headers: dict[str, str], language: str | None,
    ) -> None:
        wav = minimal_wav_silence(duration_sec=1.0)
        response = await voice_client.post(
            "/voice/api/v1/transcribe",
            files={"file": ("voice.wav", wav, "audio/wav")},
            data={"language": language} if language else {},
            headers=speech_headers,
        )
        assert response.status_code == 200
        assert response.json() == {"provider": "mock", "text": get_settings().voice.stt.mock_transcript_text}

    async def test_transcribe_unknown_webm_returns_422(
        self,
        voice_client: AsyncClient,
        speech_headers: dict[str, str],
    ) -> None:
        """Битый WebM не уходит в STT как raw PCM — 422."""
        garbage = b"\x1a\x45\xdf\xa3" + b"not-a-webm-payload"
        files = {"file": ("speech.webm", garbage, "audio/webm")}
        response = await voice_client.post(
            "/voice/api/v1/transcribe",
            files=files,
            headers=speech_headers,
        )
        assert response.status_code == 422
