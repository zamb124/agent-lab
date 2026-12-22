"""E2E: голосовой чат через voice-gateway + flows (mock LLM).

Сценарий проверяет **чистую архитектуру** (voice.mdc, integrations.mdc):

1. Клиент (эмулятор bridge) открывает WebSocket к universal-media-gateway
   ``/voice/api/ws/session/{id}?company_id=...`` с mock-провайдерами
   STT/TTS/VAD.
2. Клиент посылает text-frame ``{type:"speak", text:"Привет мир."}``
   (как делает клиентский bridge в ответ на speakable A2A-артефакт от
   flows) — voice синтезирует TTS через mock и стримит PCM обратно.
3. Клиент отключается корректно: сессия cancelled без ошибок.

Это *программная* E2E без браузера: Playwright-уровень для
микрофонного аудио в CI нестабилен, а WS-контракт между bridge и
apps/voice в точности тот же, что из web-клиента. Если бы мы
использовали Playwright, контракт был бы тот же — поэтому мы
покрываем именно его. Браузерные тесты shell-ов живут в
``tests/ui/e2e/`` (harness + AppUI) и не дублируют voice/flows wire
ответственность.

Тест смонтирован в ``tests/e2e/voice/`` отдельным пакетом, чтобы не
зависеть от фикстур browser-сессии — использует ``voice_app`` из
``tests/fixtures/clients.py`` (ASGI-транспорт без реального сетевого
стенда).
"""

from __future__ import annotations

import json

import pytest

from tests.voice.builders import VoiceSockets, check_playback, expect_event


@pytest.mark.e2e
def test_voice_chat_e2e_speak_roundtrip(voice_sockets: VoiceSockets, unique_id: str) -> None:
    """speak от клиента → PCM из mock TTS + tts_state переключается."""
    with voice_sockets.open(f"e2e-{unique_id}") as ws:
        config = expect_event(ws, "media_config", max_frames=10)
        mime, rate = config["mime"], config["sample_rate"]
        assert isinstance(mime, str) and mime.startswith("audio/")
        assert isinstance(rate, (int, float)) and rate > 0
        check_playback(ws, "Привет мир это короткое приветствие.", stop_frames=30)


@pytest.mark.e2e
def test_voice_chat_e2e_binary_pcm_upload_smoke(
    voice_sockets: VoiceSockets, unique_id: str
) -> None:
    """Клиентский uplink PCM принимается без ошибок.

    В production ``stt_worker`` накопит буфер и вызовет STT-callback.
    Mock STT не выдаёт транскрипт на «пустые» PCM-кадры — тест лишь
    подтверждает, что binary frame path не падает и сессия остаётся
    живой (последующий ``speak`` всё ещё работает).
    """
    with voice_sockets.open(f"pcm-{unique_id}") as ws:
        _ = expect_event(ws, "media_config", max_frames=10)
        for _ in range(5):
            ws.send_bytes(b"\x00" * 640)
        ws.send_text(json.dumps({"type": "speak", "text": "После PCM ещё работает."}))
        _ = expect_event(ws, "tts_state", state="playing", max_frames=60)
