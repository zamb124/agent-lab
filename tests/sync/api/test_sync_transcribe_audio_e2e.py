"""E2E на ручную транскрипцию аудио (REST + WS).

Дополняет [`test_channel_voice_transcribe_flag.py`](test_channel_voice_transcribe_flag.py),
где проверен авто-путь по флагу канала. Здесь — явный POST .../transcribe
и WS-команда `sync/messages/transcribe_audio_requested`.

Без моков: реальный sync_service, sync_worker, mock STT (`VOICE__STT__PROVIDER=mock`)
через env. Push-фреймы валидируются у user2 через WebSocket.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest

from tests.files.chunked_upload_helpers import (
    chunked_upload_file,
    platform_auxiliary_upload_spec_json,
)
from tests.fixtures.audio_bytes import minimal_wav_silence
from tests.fixtures.auth import Principal
from tests.sync.api._helpers import audio_content_block, create_topic_channel_via_http
from tests.sync.api._realtime_helpers import (
    add_member_via_http,
    connect_ws,
    http_frontend,
    http_owner,
    send_ws_command,
    wait_frame,
)


async def _upload_voice_and_send(token: str, channel_id: str) -> tuple[str, dict[str, Any]]:
    wav = minimal_wav_silence(duration_sec=0.05)
    async with http_frontend(token) as frontend_http:
        up = await chunked_upload_file(
            frontend_http,
            {},
            content=wav,
            original_name="note.wav",
            content_type="audio/wav",
            spec_json=platform_auxiliary_upload_spec_json(),
        )
        assert up.status_code == 200, up.text
        f = up.json()
    async with http_owner(token) as http:
        sr = await http.post(
            f"/sync/api/v1/channels/{channel_id}/messages",
            json={
                "thread_id": None,
                "parent_message_id": None,
                "contents": [audio_content_block(f)],
            },
        )
        assert sr.status_code == 201, sr.text
    msg = sr.json()
    audio_block = next(c for c in msg["contents"] if c["type"] == "file/audio")
    assert audio_block["data"]["transcription_status"] == "idle", (
        "Без флага канала и без явного transcribe сообщение должно быть idle"
    )
    return msg["message_id"], msg


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(120)
async def test_transcribe_audio_rest_marks_done_via_worker(
    sync_service,
    sync_worker,
    sync_auth_token,
    sync_auth_token_user2,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    """REST `POST .../messages/{id}/transcribe` → processing → done через worker."""
    user2_id = Principal(sync_auth_token_user2).user_id
    async with http_owner(sync_auth_token) as http:
        channel_id = await create_topic_channel_via_http(
            http,
            company_id=company_id,
            unique_id=unique_id,
            suffix="trrest",
            channel_name="trrest_ch",
        )
        await add_member_via_http(http, channel_id=channel_id, user_id=user2_id)

    message_id, _ = await _upload_voice_and_send(sync_auth_token, channel_id)

    async with connect_ws(sync_auth_token_user2) as ws_user2:
        async with http_owner(sync_auth_token) as http:
            tx = await http.post(
                f"/sync/api/v1/channels/{channel_id}/messages/{message_id}/transcribe",
            )
            assert tx.status_code == 200, tx.text
            tx_msg = tx.json()
            tx_audio = next(c for c in tx_msg["contents"] if c["type"] == "file/audio")
            assert tx_audio["data"]["transcription_status"] == "processing"

        # processing-апдейт публикуется op'ом
        await wait_frame(
            ws_user2,
            type_="sync/message/updated",
            where=lambda p: (
                p.get("message_id") == message_id
                and any(
                    c["type"] == "file/audio"
                    and c.get("data", {}).get("transcription_status") == "processing"
                    for c in p.get("contents", [])
                )
            ),
            timeout=10.0,
        )
        # done-апдейт публикуется воркером
        done_frame = await wait_frame(
            ws_user2,
            type_="sync/message/updated",
            where=lambda p: (
                p.get("message_id") == message_id
                and any(
                    c["type"] == "file/audio"
                    and c.get("data", {}).get("transcription_status") == "done"
                    for c in p.get("contents", [])
                )
            ),
            timeout=60.0,
        )

    audio_done = next(c for c in done_frame["payload"]["contents"] if c["type"] == "file/audio")
    text = audio_done["data"].get("transcription_text")
    assert isinstance(text, str) and text.strip() != ""
    assert "Тестовая транскрипция" in text
    speech_plain = next(
        c
        for c in done_frame["payload"]["contents"]
        if c["type"] == "text/plain" and c.get("data", {}).get("origin") == "speech"
    )
    assert "Тестовая транскрипция" in speech_plain["data"]["body"]


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(120)
async def test_transcribe_audio_via_ws_command_succeeds(
    sync_service,
    sync_worker,
    sync_auth_token,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    """WS-команда `sync/messages/transcribe_audio_requested` → reply succeeded → push done."""
    async with http_owner(sync_auth_token) as http:
        channel_id = await create_topic_channel_via_http(
            http,
            company_id=company_id,
            unique_id=unique_id,
            suffix="trws",
            channel_name="trws_ch",
        )
    message_id, _ = await _upload_voice_and_send(sync_auth_token, channel_id)

    async with connect_ws(sync_auth_token) as ws_owner:
        event_id = uuid.uuid4().hex
        await send_ws_command(
            ws_owner,
            token=sync_auth_token,
            event_type="sync/messages/transcribe_audio_requested",
            payload={"channel_id": channel_id, "message_id": message_id},
            event_id=event_id,
        )

        # Worker push and command completion come from separate publishers.
        # Reading up to one type first would discard the other if it won the race.
        reply_seen = False
        done = None
        async with asyncio.timeout(15):
            while not reply_seen or done is None:
                frame = await ws_owner.recv_platform_event(timeout=15)
                meta = frame.get("meta")
                if isinstance(meta, dict) and meta.get("causation_id") == event_id:
                    assert frame["type"] != "sync/messages/transcribe_audio_failed", frame
                    if frame["type"] == "sync/messages/transcribe_audio_succeeded":
                        reply_seen = True
                if frame["type"] != "sync/message/updated":
                    continue
                payload = frame.get("payload")
                if not isinstance(payload, dict) or payload.get("message_id") != message_id:
                    continue
                contents = payload["contents"]
                assert isinstance(contents, list)
                for block in contents:
                    assert isinstance(block, dict) and isinstance(block["data"], dict)
                    if block["type"] == "file/audio":
                        status = block["data"]["transcription_status"]
                        assert status != "failed", block["data"].get("transcription_error")
                        if status == "done":
                            done = contents

    audio_done = next(c for c in done if isinstance(c, dict) and c["type"] == "file/audio")
    assert isinstance(audio_done["data"], dict)
    text = audio_done["data"].get("transcription_text")
    assert isinstance(text, str) and text.strip() != ""
    speech_plain = next(
        c
        for c in done
        if isinstance(c, dict) and c["type"] == "text/plain"
        and isinstance(c["data"], dict) and c["data"].get("origin") == "speech"
    )
    assert isinstance(speech_plain["data"], dict)
    body = speech_plain["data"]["body"]
    assert isinstance(body, str) and "Тестовая транскрипция" in body
