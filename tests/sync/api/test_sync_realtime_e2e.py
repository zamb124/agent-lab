"""E2E realtime-сценарии sync через настоящий WebSocket.

Все тесты идут через `sync_service` (Granian на 127.0.0.1:9005) и
`sync_worker` (TaskIQ); никаких моков, monkeypatch или подмен внутренностей.

Для каждого сценария:
  1. Создаём namespace + topic-канал.
  2. Подключаем (где надо) пользователей-участников через REST.
  3. Открываем по одному WebSocket на каждого подписчика, ждём готовности.
  4. Триггерим действие (REST) и ждём конкретный push-фрейм у каждого.

Контракт фреймов фиксируется тестами: при изменении формы payload или
канонического имени (`sync/<entity>/<verb>`) тесты падают, что и нужно.
"""

from __future__ import annotations

import asyncio

import pytest

from tests.fixtures.auth import Principal
from tests.sync.api._helpers import (
    create_topic_channel_via_http,
    seed_namespace_via_repo,
)
from tests.sync.api._realtime_helpers import (
    add_member_via_http,
    add_third_user,
    connect_ws,
    http_owner,
    send_text_message,
    wait_frame,
)
from tests.sync.conftest import require_sync_di


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(120)
async def test_three_clients_message_created_broadcast(
    sync_service,
    sync_worker,
    sync_auth_token,
    sync_auth_token_user2,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    user2_id = Principal(sync_auth_token_user2).user_id
    user3_id = f"sync_user3_{unique_id}"
    sync_auth_token_user3 = await add_third_user(company_id=company_id, user_id=user3_id)

    async with http_owner(sync_auth_token) as http:
        channel_id = await create_topic_channel_via_http(
            http,
            company_id=company_id,
            unique_id=unique_id,
            suffix="three",
            channel_name="three_clients",
        )
        await add_member_via_http(http, channel_id=channel_id, user_id=user2_id)
        await add_member_via_http(http, channel_id=channel_id, user_id=user3_id)

    async with (
        connect_ws(sync_auth_token) as ws_owner,
        connect_ws(sync_auth_token_user2) as ws_user2,
        connect_ws(sync_auth_token_user3) as ws_user3,
    ):
        await asyncio.sleep(0.3)

        async with http_owner(sync_auth_token) as http:
            sent = await send_text_message(
                http,
                channel_id=channel_id,
                text=f"three-broadcast {unique_id}",
            )
        message_id = sent["message_id"]

        async def wait_for(ws):
            return await wait_frame(
                ws,
                type_="sync/message/created",
                where=lambda p: (
                    p.get("channel_id") == channel_id and p.get("message_id") == message_id
                ),
                timeout=20.0,
            )

        owner_frame, user2_frame, user3_frame = await asyncio.gather(
            wait_for(ws_owner), wait_for(ws_user2), wait_for(ws_user3)
        )

    for frame in (owner_frame, user2_frame, user3_frame):
        assert frame["payload"]["message_id"] == message_id
        assert frame["payload"]["channel_id"] == channel_id
        text_block = next(c for c in frame["payload"]["contents"] if c["type"] == "text/plain")
        assert text_block["data"]["body"] == f"three-broadcast {unique_id}"


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(120)
async def test_message_reaction_changed_broadcast(
    sync_service,
    sync_worker,
    sync_auth_token,
    sync_auth_token_user2,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    user2_id = Principal(sync_auth_token_user2).user_id
    async with http_owner(sync_auth_token) as http:
        channel_id = await create_topic_channel_via_http(
            http,
            company_id=company_id,
            unique_id=unique_id,
            suffix="react",
            channel_name="react_ch",
        )
        await add_member_via_http(http, channel_id=channel_id, user_id=user2_id)
        sent = await send_text_message(
            http, channel_id=channel_id, text=f"hi {unique_id}"
        )
    message_id = sent["message_id"]

    async with connect_ws(sync_auth_token) as ws_owner:
        await asyncio.sleep(0.3)
        async with http_owner(sync_auth_token_user2) as http2:
            r = await http2.post(
                f"/sync/api/v1/channels/{channel_id}/messages/{message_id}/react",
                json={
                    "channel_id": channel_id,
                    "message_id": message_id,
                    "emoji": "👍",
                },
            )
            assert r.status_code == 200, r.text

        frame = await wait_frame(
            ws_owner,
            type_="sync/message/reaction_changed",
            where=lambda p: p.get("message_id") == message_id and p.get("channel_id") == channel_id,
            timeout=15.0,
        )

    reactions = frame["payload"]["reactions"]
    assert isinstance(reactions, list) and len(reactions) >= 1
    emojis = [r.get("emoji") for r in reactions]
    assert "👍" in emojis


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(120)
async def test_message_reply_propagates_parent_message_id(
    sync_service,
    sync_worker,
    sync_auth_token,
    sync_auth_token_user2,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    user2_id = Principal(sync_auth_token_user2).user_id
    async with http_owner(sync_auth_token) as http:
        channel_id = await create_topic_channel_via_http(
            http,
            company_id=company_id,
            unique_id=unique_id,
            suffix="reply",
            channel_name="reply_ch",
        )
        await add_member_via_http(http, channel_id=channel_id, user_id=user2_id)
        root = await send_text_message(
            http, channel_id=channel_id, text=f"root {unique_id}"
        )
    root_id = root["message_id"]

    async with connect_ws(sync_auth_token) as ws_owner:
        await asyncio.sleep(0.3)
        async with http_owner(sync_auth_token_user2) as http2:
            reply = await send_text_message(
                http2,
                channel_id=channel_id,
                text=f"reply {unique_id}",
                parent_message_id=root_id,
            )
        reply_id = reply["message_id"]

        frame = await wait_frame(
            ws_owner,
            type_="sync/message/created",
            where=lambda p: p.get("message_id") == reply_id,
            timeout=15.0,
        )

    assert frame["payload"]["parent_message_id"] == root_id
    assert frame["payload"]["channel_id"] == channel_id


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(120)
async def test_message_updated_broadcast_on_edit(
    sync_service,
    sync_worker,
    sync_auth_token,
    sync_auth_token_user2,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    user2_id = Principal(sync_auth_token_user2).user_id
    async with http_owner(sync_auth_token) as http:
        channel_id = await create_topic_channel_via_http(
            http,
            company_id=company_id,
            unique_id=unique_id,
            suffix="edit",
            channel_name="edit_ch",
        )
        await add_member_via_http(http, channel_id=channel_id, user_id=user2_id)
        sent = await send_text_message(
            http, channel_id=channel_id, text=f"v1 {unique_id}"
        )
    message_id = sent["message_id"]

    async with connect_ws(sync_auth_token_user2) as ws_user2:
        await asyncio.sleep(0.3)
        async with http_owner(sync_auth_token) as http:
            r = await http.patch(
                f"/sync/api/v1/channels/{channel_id}/messages/{message_id}",
                json={
                    "contents": [
                        {"type": "text/plain", "order": 0, "data": {"body": f"v2 {unique_id}"}},
                    ]
                },
            )
            assert r.status_code == 200, r.text

        frame = await wait_frame(
            ws_user2,
            type_="sync/message/updated",
            where=lambda p: p.get("message_id") == message_id,
            timeout=15.0,
        )

    text_content = next(c for c in frame["payload"]["contents"] if c["type"] == "text/plain")
    assert text_content["data"]["body"] == f"v2 {unique_id}"
    assert frame["payload"].get("edited_at") is not None


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(120)
async def test_message_deleted_broadcast(
    sync_service,
    sync_worker,
    sync_auth_token,
    sync_auth_token_user2,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    user2_id = Principal(sync_auth_token_user2).user_id
    async with http_owner(sync_auth_token) as http:
        channel_id = await create_topic_channel_via_http(
            http,
            company_id=company_id,
            unique_id=unique_id,
            suffix="del",
            channel_name="del_ch",
        )
        await add_member_via_http(http, channel_id=channel_id, user_id=user2_id)
        sent = await send_text_message(
            http, channel_id=channel_id, text=f"to-delete {unique_id}"
        )
    message_id = sent["message_id"]

    async with connect_ws(sync_auth_token_user2) as ws_user2:
        await asyncio.sleep(0.3)
        async with http_owner(sync_auth_token) as http:
            r = await http.delete(f"/sync/api/v1/channels/{channel_id}/messages/{message_id}")
            assert r.status_code == 200, r.text

        frame = await wait_frame(
            ws_user2,
            type_="sync/message/deleted",
            where=lambda p: p.get("message_id") == message_id and p.get("channel_id") == channel_id,
            timeout=15.0,
        )

    assert frame["payload"]["message_id"] == message_id
    assert frame["payload"]["channel_id"] == channel_id


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(120)
async def test_channel_read_updated_broadcast_on_mark_read(
    sync_service,
    sync_worker,
    sync_auth_token,
    sync_auth_token_user2,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    user2_id = Principal(sync_auth_token_user2).user_id
    async with http_owner(sync_auth_token) as http:
        channel_id = await create_topic_channel_via_http(
            http,
            company_id=company_id,
            unique_id=unique_id,
            suffix="read",
            channel_name="read_ch",
        )
        await add_member_via_http(http, channel_id=channel_id, user_id=user2_id)
        await send_text_message(
            http, channel_id=channel_id, text=f"trigger {unique_id}"
        )

    async with connect_ws(sync_auth_token) as ws_owner:
        await asyncio.sleep(0.3)
        async with http_owner(sync_auth_token_user2) as http2:
            r = await http2.post(f"/sync/api/v1/channels/{channel_id}/read")
            assert r.status_code == 204, r.text

        frame = await wait_frame(
            ws_owner,
            type_="sync/channel/read_updated",
            where=lambda p: (
                p.get("channel_id") == channel_id and p.get("reader_user_id") == user2_id
            ),
            timeout=15.0,
        )

    assert isinstance(frame["payload"]["read_at"], str) and frame["payload"]["read_at"] != ""


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(120)
async def test_forward_publishes_message_created_in_target_channel(
    sync_service,
    sync_worker,
    sync_auth_token,
    sync_auth_token_user2,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    user2_id = Principal(sync_auth_token_user2).user_id
    user3_id = f"sync_user3_fwd_{unique_id}"
    sync_auth_token_user3 = await add_third_user(company_id=company_id, user_id=user3_id)

    async with http_owner(sync_auth_token) as http:
        ns_a = f"ns_{unique_id}_fwd_a"
        ns_b = f"ns_{unique_id}_fwd_b"
        await seed_namespace_via_repo(require_sync_di(), company_id, ns_a)
        await seed_namespace_via_repo(require_sync_di(), company_id, ns_b)

        cr_a = await http.post(
            "/sync/api/v1/channels/",
            json={"namespace": ns_a, "type": "topic", "name": "fwd_src", "is_private": False},
        )
        assert cr_a.status_code == 201
        channel_a = cr_a.json()["channel_id"]
        cr_b = await http.post(
            "/sync/api/v1/channels/",
            json={"namespace": ns_b, "type": "topic", "name": "fwd_dst", "is_private": False},
        )
        assert cr_b.status_code == 201
        channel_b = cr_b.json()["channel_id"]

        await add_member_via_http(http, channel_id=channel_a, user_id=user2_id)
        await add_member_via_http(http, channel_id=channel_b, user_id=user3_id)
        sent = await send_text_message(
            http, channel_id=channel_a, text=f"to-fwd {unique_id}"
        )
        message_id = sent["message_id"]

    async with connect_ws(sync_auth_token_user3) as ws_user3:
        await asyncio.sleep(0.3)
        async with http_owner(sync_auth_token) as http:
            r = await http.post(
                f"/sync/api/v1/channels/{channel_a}/messages/{message_id}/forward",
                json={
                    "from_channel_id": channel_a,
                    "message_id": message_id,
                    "to_channel_id": channel_b,
                },
            )
            assert r.status_code == 201, r.text
            forwarded_id = r.json()["message_id"]

        frame = await wait_frame(
            ws_user3,
            type_="sync/message/created",
            where=lambda p: (
                p.get("channel_id") == channel_b and p.get("message_id") == forwarded_id
            ),
            timeout=15.0,
        )

    forwarded_from = frame["payload"].get("forwarded_from")
    assert isinstance(forwarded_from, dict)
    assert forwarded_from.get("channel_id") == channel_a


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(120)
async def test_mention_broadcast_includes_mentioned_user_ids(
    sync_service,
    sync_worker,
    sync_auth_token,
    sync_auth_token_user2,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    user2_id = Principal(sync_auth_token_user2).user_id
    async with http_owner(sync_auth_token) as http:
        channel_id = await create_topic_channel_via_http(
            http,
            company_id=company_id,
            unique_id=unique_id,
            suffix="mention",
            channel_name="mention_ch",
        )
        await add_member_via_http(http, channel_id=channel_id, user_id=user2_id)

    async with connect_ws(sync_auth_token_user2) as ws_user2:
        await asyncio.sleep(0.3)
        async with http_owner(sync_auth_token) as http:
            sent = await send_text_message(
                http,
                channel_id=channel_id,
                text=f"hey @{user2_id} {unique_id}",
                mentioned_user_ids=[user2_id],
            )
        message_id = sent["message_id"]

        frame = await wait_frame(
            ws_user2,
            type_="sync/message/created",
            where=lambda p: p.get("message_id") == message_id,
            timeout=15.0,
        )

    mentioned = frame["payload"].get("mentioned_user_ids")
    assert isinstance(mentioned, list) and user2_id in mentioned
    text_block = next(c for c in frame["payload"]["contents"] if c["type"] == "text/plain")
    text_mentions = text_block["data"].get("mentions")
    assert isinstance(text_mentions, list) and user2_id in text_mentions


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(100)
async def test_read_stops_at_rendered_message(
    sync_service, sync_worker, sync_auth_token, sync_auth_token_user2,
    sync_database: None, company_id: str, unique_id: str,
) -> None:
    """A second tab and an in-flight delivery must not move the cursor past what was seen."""
    user_id = Principal(sync_auth_token_user2).user_id
    async with http_owner(sync_auth_token) as sender, http_owner(sync_auth_token_user2) as reader:
        channel_id = await create_topic_channel_via_http(
            sender, company_id=company_id, unique_id=unique_id, suffix="seen", channel_name="seen",
        )
        await add_member_via_http(sender, channel_id=channel_id, user_id=user_id)
        first = await send_text_message(sender, channel_id=channel_id, text="visible")
        second = await send_text_message(sender, channel_id=channel_id, text="new", mentioned_user_ids=[user_id])
        endpoint = f"/sync/api/v1/channels/{channel_id}/read"

        async def verify(expected: int, seen: str) -> None:
            response = await reader.get("/sync/api/v1/channels/", params={"limit": 200})
            assert response.status_code == 200
            row = next(item for item in response.json()["items"] if item["channel_id"] == channel_id)
            assert row["unread_count"] == expected
            assert row["mention_unread_count"] == expected
            assert row["last_read_message_id"] == seen
            assert row["last_message_id"] == second["message_id"]

        async def read(message_id: str) -> int:
            return (await reader.post(endpoint, json={"through_message_id": message_id})).status_code

        assert await read(first["message_id"]) == 204
        await verify(1, first["message_id"])
        assert await read("unknown") == 404
        other = await create_topic_channel_via_http(
            sender, company_id=company_id, unique_id=unique_id, suffix="outside", channel_name="outside",
        )
        unrelated = await send_text_message(sender, channel_id=other, text="private")
        assert await read(unrelated["message_id"]) == 404
        messages = f"/sync/api/v1/channels/{channel_id}/messages"
        foreign = await reader.post(f"{messages}/{unrelated['message_id']}/read")
        assert foreign.status_code == 404
        thread = await sender.post("/sync/api/v1/threads/", json={"root_message_id": first["message_id"]})
        assert thread.status_code == 201
        reply = await sender.post(messages, json={
            "thread_id": thread.json()["thread_id"], "parent_message_id": first["message_id"],
            "contents": [{"type": "text/plain", "data": {"body": "only in thread"}, "order": 0}],
        })
        assert reply.status_code == 201
        assert await read(reply.json()["message_id"]) == 404
        removed = await send_text_message(sender, channel_id=channel_id, text="removed")
        removed_id = removed["message_id"]
        assert (await sender.delete(f"{messages}/{removed_id}")).is_success
        assert await read(removed_id) == 404
        assert (await reader.post(f"{messages}/{removed_id}/read")).status_code == 404
        await verify(1, first["message_id"])
        assert await asyncio.gather(*(read(m["message_id"]) for m in [second, first, second])) == [204] * 3
        assert await read(first["message_id"]) == 204
        await verify(0, second["message_id"])
