from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator, Iterator
from concurrent.futures import CancelledError as FuturesCancelledError
from contextlib import contextmanager, suppress
from typing import override

from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession

from apps.voice.providers.base import BaseVADProvider
from apps.voice.providers.streaming_adapters import StreamingSTTProvider
from core.clients.stt_client import MockSTTClient, STTTranscriptionResult
from core.clients.tts_pronunciation.models import PronunciationRule
from core.clients.tts_streaming import BaseTTSStreamer
from core.types import JsonObject, parse_json_object


def pronunciation_rule(kind, pattern, replacement, **kwargs) -> PronunciationRule:
    return PronunciationRule(
        pronunciation_rule_id=str(uuid.uuid4()),
        kind=kind,
        pattern=pattern,
        replacement=replacement,
        **kwargs,
    )


class VoiceSockets:
    def __init__(self, client: TestClient) -> None:
        self._client = client

    @contextmanager
    def open(self, session_id: str) -> Iterator[WebSocketTestSession]:
        url = (
            f"/voice/api/ws/session/{session_id}?company_id=system"
            "&stt_provider_name=mock&tts_provider_name=mock&vad_provider_name=mock"
        )
        # Starlette can cancel its background future during shutdown only.
        session = self._client.websocket_connect(url)
        ws = session.__enter__()
        try:
            yield ws
        finally:
            with suppress(FuturesCancelledError):
                session.__exit__(None, None, None)


def _receive(ws: WebSocketTestSession) -> dict[str, object]:
    message = ws.receive()
    if not isinstance(message, dict):
        raise AssertionError(f"Expected a WebSocket frame, got {type(message).__name__}")
    if message.get("type") in {"websocket.close", "websocket.disconnect"}:
        raise AssertionError(
            f"Voice closed: code={message.get('code')} reason={message.get('reason')}"
        )
    return message


def expect_event(
    ws: WebSocketTestSession, kind: str, *, max_frames: int = 80, **fields: str,
) -> JsonObject:
    """Read until the event matches all requested fields, allowing interleaved PCM."""
    for _ in range(max_frames):
        text = _receive(ws).get("text")
        if isinstance(text, str):
            data = parse_json_object(text)
            if data.get("type") == kind and all(data.get(k) == v for k, v in fields.items()):
                return data
    raise AssertionError(f"Missing {kind} {fields} after {max_frames} frames")


def check_playback(ws: WebSocketTestSession, phrase: str, *, stop_frames: int) -> None:
    """Playback requires both audio and the state transition, in either order."""
    ws.send_text(json.dumps({"type": "speak", "text": phrase}))
    playing = pcm = False
    for _ in range(120):
        message = _receive(ws)
        if message.get("bytes"):
            pcm = True
        text = message.get("text")
        if isinstance(text, str):
            event = parse_json_object(text)
            if event.get("type") == "tts_state" and event.get("state") == "playing":
                playing = True
        if playing and pcm:
            break
    assert playing, "После speak должен прийти tts_state=playing"
    assert pcm, "После speak должен прийти PCM"
    ws.send_text(json.dumps({"type": "stop_playback"}))
    _ = expect_event(ws, "tts_state", state="stopped", max_frames=stop_frames)


class FakeTTSStreamer(BaseTTSStreamer):
    """Тестовый streamer: возвращает байты фиксированной длины на каждый кусок."""

    def __init__(self, *, bytes_per_call: int = 32) -> None:
        self._bytes_per_call: int = bytes_per_call
        self.calls: list[str] = []

    @property
    @override
    def provider(self) -> str:
        return "fake"

    @property
    @override
    def content_type(self) -> str:
        return "audio/L16"

    @property
    @override
    def sample_rate(self) -> int:
        return 16000

    @override
    async def synthesize_chunk(self, text: str) -> bytes:
        self.calls.append(text)
        return bytes([0x11] * self._bytes_per_call)

    @override
    async def astream(self, text_stream: AsyncIterator[str]) -> AsyncIterator[bytes]:
        async for piece in text_stream:
            if piece:
                yield await self.synthesize_chunk(piece)


class FakeChannel:
    """Минимальный VoiceClientChannel-совместимый мок."""

    def __init__(self) -> None:
        self.is_open = True
        self.pcm_frames: list[bytes] = []
        self.tts_states: list[str] = []
        self.errors: list[tuple[str, str]] = []

    async def send_pcm(self, audio_bytes: bytes) -> None:
        self.pcm_frames.append(audio_bytes)

    async def send_tts_state(self, state: str) -> None:
        self.tts_states.append(state)

    async def send_error(self, *, code: str, detail: str) -> None:
        self.errors.append((code, detail))


class MockVADProvider(BaseVADProvider):
    """Тестовая дорожка кодирует тишину нулевыми отсчётами."""

    @override
    async def detect_speech(self, audio_pcm: bytes, sample_rate: int) -> bool:
        return any(audio_pcm)

    @override
    def reset_state(self) -> None:
        pass


class MockSTTProvider(StreamingSTTProvider):
    """Подсчёт финальных транскрипций через рабочий адаптер Voice."""

    def __init__(self, text: str) -> None:
        super().__init__(stt_client=MockSTTClient(transcript_text=text))
        self.call_count: int = 0

    @override
    async def flush_buffer(self) -> STTTranscriptionResult | None:
        result = await super().flush_buffer()
        if result is not None:
            self.call_count += 1
        return result
