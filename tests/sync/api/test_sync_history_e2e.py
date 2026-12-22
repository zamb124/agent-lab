"""E2E-сценарии «открываешь чат — история на месте, скролл вверх работает».

Все запросы идут к реальному `sync_service` (uvicorn 127.0.0.1:9005). Между
отправкой и чтением создаём НОВЫЙ `httpx2.AsyncClient` — это имитирует
перезагрузку UI/F5: cookies/токен сохраняются, но соединение свежее.
"""

from __future__ import annotations

import asyncio
from itertools import batched

import pytest
from httpx2 import AsyncClient

from apps.sync.models.messages import MessageRead
from core.types import JsonObject, require_json_object
from tests.fixtures.auth import Principal
from tests.fixtures.json_fields import object_rows, required_string
from tests.sync.api._helpers import create_topic_channel_via_http
from tests.sync.api._realtime_helpers import (
    add_member_via_http,
    http_owner,
    send_text_message,
)


def _text(message: JsonObject) -> str:
    block = next(c for c in object_rows(message, "contents") if c["type"] == "text/plain")
    return required_string(require_json_object(block["data"]), "body")


async def _send_page(client: AsyncClient, channel_id: str, numbers: range) -> list[tuple[str, str]]:
    """Keep page boundaries ordered. Concurrent POSTs are ordered by their server receipts."""
    async def send(number: int) -> tuple[MessageRead, str]:
        text = f"m{number:02d}"
        receipt = await send_text_message(client, channel_id=channel_id, text=text)
        return MessageRead.model_validate(receipt), text

    sent = [await send(numbers[0])]
    for batch in batched(numbers[1:-1], 4):
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(send(number)) for number in batch]
        sent.extend(task.result() for task in tasks)
    sent.append(await send(numbers[-1]))
    sent.sort(key=lambda item: (item[0].sent_at, item[0].message_id))
    return [(message.message_id, text) for message, text in sent]


def _page_items(page: JsonObject) -> list[tuple[str, str]]:
    return [(required_string(row, "message_id"), _text(row)) for row in object_rows(page, "items")]


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(60)
async def test_history_visible_in_fresh_http_client_after_send(
    sync_service,
    sync_worker,
    sync_auth_token,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    """Owner шлёт 3 сообщения через одного клиента, второй (новый) клиент видит их."""
    async with http_owner(sync_auth_token) as http_send:
        channel_id = await create_topic_channel_via_http(
            http_send,
            company_id=company_id,
            unique_id=unique_id,
            suffix="hist1",
            channel_name="hist1_ch",
        )
        sent_ids: list[str] = []
        for i in range(3):
            sent = await send_text_message(
                http_send,
                channel_id=channel_id,
                text=f"msg{i:02d} {unique_id}",
            )
            sent_ids.append(sent["message_id"])

    async with http_owner(sync_auth_token) as http_read:
        r = await http_read.get(f"/sync/api/v1/channels/{channel_id}/messages")
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert [m["message_id"] for m in items] == sent_ids
    bodies = [_text(m) for m in items]
    assert bodies == [f"msg{i:02d} {unique_id}" for i in range(3)]


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(60)
async def test_history_visible_for_other_member_in_fresh_http_client(
    sync_service,
    sync_worker,
    sync_auth_token,
    sync_auth_token_user2,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    """User2 заходит в канал «впервые» (новый HTTP-клиент) и видит ленту."""
    user2_id = Principal(sync_auth_token_user2).user_id
    async with http_owner(sync_auth_token) as http:
        channel_id = await create_topic_channel_via_http(
            http,
            company_id=company_id,
            unique_id=unique_id,
            suffix="hist2",
            channel_name="hist2_ch",
        )
        await add_member_via_http(http, channel_id=channel_id, user_id=user2_id)
        for i in range(5):
            await send_text_message(
                http,
                channel_id=channel_id,
                text=f"o{i} {unique_id}",
            )

    async with http_owner(sync_auth_token_user2) as http_user2:
        r = await http_user2.get(f"/sync/api/v1/channels/{channel_id}/messages")
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 5
    bodies = [_text(m) for m in items]
    assert bodies == [f"o{i} {unique_id}" for i in range(5)]


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(120)
async def test_history_pagination_loads_older_messages_with_before(
    sync_service,
    sync_worker,
    sync_auth_token,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    """30 сообщений: первая страница — 20 самых свежих + cursor, вторая — 10 старших."""
    async with http_owner(sync_auth_token) as http:
        channel_id = await create_topic_channel_via_http(
            http,
            company_id=company_id,
            unique_id=unique_id,
            suffix="page",
            channel_name="page_ch",
        )
        older = await _send_page(http, channel_id, range(10))
        newer = await _send_page(http, channel_id, range(10, 30))

    async with http_owner(sync_auth_token) as http_read:
        page1 = await http_read.get(f"/sync/api/v1/channels/{channel_id}/messages?limit=20")
        assert page1.status_code == 200
        body1 = page1.json()
        assert len(body1["items"]) == 20
        assert isinstance(body1["next_cursor"], str) and body1["next_cursor"] != ""
        items = _page_items(body1)
        assert items == newer
        assert (items[0][1], items[-1][1]) == ("m10", "m29")

        page2 = await http_read.get(
            f"/sync/api/v1/channels/{channel_id}/messages?before={body1['next_cursor']}&limit=20"
        )
        assert page2.status_code == 200
        body2 = page2.json()
        assert len(body2["items"]) == 10
        assert body2["next_cursor"] is None
        items = _page_items(body2)
        assert items == older
        assert (items[0][1], items[-1][1]) == ("m00", "m09")


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(60)
async def test_history_excludes_deleted_messages(
    sync_service,
    sync_worker,
    sync_auth_token,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    async with http_owner(sync_auth_token) as http:
        channel_id = await create_topic_channel_via_http(
            http,
            company_id=company_id,
            unique_id=unique_id,
            suffix="del",
            channel_name="del_history",
        )
        m1 = (
            await send_text_message(
                http, channel_id=channel_id, text=f"keep1 {unique_id}"
            )
        )["message_id"]
        m2 = (
            await send_text_message(
                http, channel_id=channel_id, text=f"to-delete {unique_id}"
            )
        )["message_id"]
        m3 = (
            await send_text_message(
                http, channel_id=channel_id, text=f"keep2 {unique_id}"
            )
        )["message_id"]
        r = await http.delete(f"/sync/api/v1/channels/{channel_id}/messages/{m2}")
        assert r.status_code == 200, r.text

    async with http_owner(sync_auth_token) as http_read:
        r = await http_read.get(f"/sync/api/v1/channels/{channel_id}/messages")
    assert r.status_code == 200
    items = r.json()["items"]
    ids = [m["message_id"] for m in items]
    assert ids == [m1, m3]
    assert m2 not in ids


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(60)
async def test_history_reflects_edits_and_reactions(
    sync_service,
    sync_worker,
    sync_auth_token,
    sync_auth_token_user2,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    """После edit и react в GET ленте — новый текст и реакции."""
    user2_id = Principal(sync_auth_token_user2).user_id
    async with http_owner(sync_auth_token) as http:
        channel_id = await create_topic_channel_via_http(
            http,
            company_id=company_id,
            unique_id=unique_id,
            suffix="edreact",
            channel_name="edreact_ch",
        )
        await add_member_via_http(http, channel_id=channel_id, user_id=user2_id)
        sent = await send_text_message(
            http, channel_id=channel_id, text=f"v1 {unique_id}"
        )
        message_id = sent["message_id"]
        e = await http.patch(
            f"/sync/api/v1/channels/{channel_id}/messages/{message_id}",
            json={
                "contents": [
                    {"type": "text/plain", "order": 0, "data": {"body": f"v2 {unique_id}"}},
                ]
            },
        )
        assert e.status_code == 200, e.text

    async with http_owner(sync_auth_token_user2) as http2:
        rr = await http2.post(
            f"/sync/api/v1/channels/{channel_id}/messages/{message_id}/react",
            json={
                "channel_id": channel_id,
                "message_id": message_id,
                "emoji": "🔥",
            },
        )
        assert rr.status_code == 200, rr.text

    async with http_owner(sync_auth_token) as http_read:
        r = await http_read.get(f"/sync/api/v1/channels/{channel_id}/messages")
    assert r.status_code == 200
    items = r.json()["items"]
    assert len(items) == 1
    msg = items[0]
    assert msg["message_id"] == message_id
    assert msg.get("edited_at") is not None
    text_block = next(c for c in msg["contents"] if c["type"] == "text/plain")
    assert text_block["data"]["body"] == f"v2 {unique_id}"
    emojis = [r.get("emoji") for r in msg.get("reactions", [])]
    assert "🔥" in emojis
