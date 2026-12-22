from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from concurrent.futures import CancelledError as FuturesCancelledError
from contextlib import contextmanager, suppress

from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession

from core.clients.tts_pronunciation.models import PronunciationRule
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
