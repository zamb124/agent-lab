"""Контрактные тесты WS-сессии voice: text-frames uplink/downlink.

Проверяется фактический wire-контракт между клиентом (bridge) и
universal-media-gateway `apps/voice`. Сервис не знает про flows/A2A;
в тестах используются mock-провайдеры STT/TTS/VAD через переменные
окружения (см. `tests/fixtures/clients.py::voice_app`).

Контракт:

* сразу после ``accept`` клиент получает ``{"type":"media_config",...}``;
* ``{"type":"speak","text":"..."}`` uplink → PCM (binary) downlink +
  ``{"type":"tts_state","state":"playing"}``;
* ``{"type":"stop_playback"}`` uplink → ``tts_state=stopped``;
* ``{"type":"<unknown>"}`` uplink → ``{"type":"error","code":"voice/ws/bad_command",...}``;
* невалидный JSON uplink → ``voice/ws/bad_json``;
* ``end_of_utterance`` не бросает ошибок и может идти без текста;
* PCM-кадры binary uplink принимаются без ошибок.

Все проверки объединены в один тест, чтобы не платить за прогрев
FastAPI приложения на каждый ассерт.
"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from tests.voice.builders import VoiceSockets, check_playback, expect_event


def test_voice_ws_requires_company_id(voice_app, unique_id: str) -> None:
    """Без ``company_id`` endpoint закрывает сокет с кодом 1008."""
    with TestClient(voice_app) as client:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(
                f"/voice/api/ws/session/need-company-{unique_id}?company_id="
            ) as ws:
                ws.receive_text()


@pytest.mark.timeout(30)
def test_voice_ws_full_text_frame_contract(
    voice_sockets: VoiceSockets, unique_id: str
) -> None:
    """Полный контракт text/binary фреймов uplink и downlink.

    Один сокет проходит через все состояния протокола.
    """
    sid = f"contract-{unique_id}"
    with voice_sockets.open(sid) as ws:
        media_cfg = expect_event(ws, "media_config")
        mime = media_cfg.get("mime")
        assert isinstance(mime, str) and mime != ""
        sample_rate = media_cfg.get("sample_rate")
        assert isinstance(sample_rate, int) and sample_rate > 0
        channels_raw = media_cfg.get("channels", 1)
        channels = channels_raw if isinstance(channels_raw, int) else 1
        assert channels >= 1
        uplink_raw = media_cfg.get("uplink")
        assert isinstance(uplink_raw, dict)
        assert uplink_raw.get("encoding") == "pcm_s16le"
        assert uplink_raw.get("sample_rate") == 16000
        assert uplink_raw.get("channels") == 1

        ws.send_text(json.dumps({"type": "this_is_not_a_real_command"}))
        _ = expect_event(ws, "error", code="voice/ws/bad_command")
        ws.send_text("this is not JSON at all {")
        _ = expect_event(ws, "error", code="voice/ws/bad_json")
        ws.send_text(json.dumps({"type": "speak"}))
        _ = expect_event(ws, "error", code="voice/ws/bad_command")
        ws.send_text(json.dumps({"type": "end_of_utterance"}))
        for _ in range(3):
            ws.send_bytes(b"\x01\x00" * 320)
        check_playback(ws, "Это первое тестовое предложение.", stop_frames=80)
