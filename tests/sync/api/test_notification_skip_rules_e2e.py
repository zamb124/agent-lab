"""Платформенные уведомления sync (notify_user через TaskIQ): правила skip.

Все компоненты — реальные (PostgreSQL, Redis, TaskIQ worker, sync_service).
Никаких моков и monkeypatch. Принцип проверки:

  - Подписываемся на `platform:events` через `redis_pubsub_listener`
    (контракт `core.events.dispatcher`).
  - Триггерим `op_messages_send` через REST.
  - Ждём (или НЕ ждём) платформенный push-фрейм:
    * `sync/message/created` — domain push, всегда (для участников канала).
    * `notify/sync/sync_new_message_received` — уведомление, только если
      получатель оффлайн в sync WS, не упомянут и в канале не выставлен mute.
    * `notify/sync/mention_received` — упоминание, всегда (даже при онлайне),
      если только не выставлен mute канала.
"""

from __future__ import annotations

import uuid

import pytest

from tests.fixtures.auth import Principal
from tests.fixtures.platform_events import PlatformEventsReceive
from tests.sync.api._helpers import create_topic_channel_via_http
from tests.sync.api._realtime_helpers import (
    add_member_via_http,
    connect_ws,
    http_owner,
    send_text_message,
    wait_sync_ws_offline,
    wait_sync_ws_online,
)


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(60)
async def test_notify_user_skipped_when_recipient_has_sync_ws_presence(
    sync_service,
    sync_worker,
    sync_auth_token,
    sync_auth_token_user2,
    sync_database: None,
    company_id: str,
    unique_id: str,
    platform_events_listener: PlatformEventsReceive,
) -> None:
    """User2 онлайн в sync WS → `notify/sync/sync_new_message_received` НЕ публикуется."""
    user2_id = Principal(sync_auth_token_user2).user_id

    async with http_owner(sync_auth_token) as http:
        channel_id = await create_topic_channel_via_http(
            http,
            company_id=company_id,
            unique_id=unique_id,
            suffix="presence",
            channel_name="presence_ch",
        )
        await add_member_via_http(http, channel_id=channel_id, user_id=user2_id)

    async with connect_ws(sync_auth_token_user2) as _ws_user2:
        await wait_sync_ws_online(user2_id, company_id=company_id)
        async with http_owner(sync_auth_token) as http:
            await send_text_message(
                http,
                channel_id=channel_id,
                text=f"presence-skip {unique_id}",
            )
        notify_events = await platform_events_listener(
            "notify/sync/sync_new_message_received",
            user2_id,
            4.0,
        )

    assert notify_events == [], (
        f"notify-push для user2 не должен прийти при онлайн-presence; got={notify_events!r}"
    )


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(60)
async def test_notify_user_delivered_when_recipient_offline(
    sync_service,
    sync_worker,
    sync_auth_token,
    sync_auth_token_user2,
    sync_database: None,
    company_id: str,
    unique_id: str,
    platform_events_listener: PlatformEventsReceive,
) -> None:
    """User2 офлайн (нет WS) → ждём `notify/sync/sync_new_message_received` через TaskIQ."""
    user2_id = Principal(sync_auth_token_user2).user_id
    await wait_sync_ws_offline(user2_id, company_id=company_id)

    async with http_owner(sync_auth_token) as http:
        channel_id = await create_topic_channel_via_http(
            http,
            company_id=company_id,
            unique_id=unique_id,
            suffix="offline",
            channel_name="offline_ch",
        )
        await add_member_via_http(http, channel_id=channel_id, user_id=user2_id)
        await send_text_message(
            http,
            channel_id=channel_id,
            text=f"offline-deliver {unique_id} {uuid.uuid4().hex[:6]}",
        )

    notify_events = await platform_events_listener(
        "notify/sync/sync_new_message_received",
        user2_id,
        10.0,
        match=lambda payload: payload.get("data", {}).get("channel_id") == channel_id,
    )
    assert len(notify_events) >= 1, (
        f"ожидалось хотя бы одно notify-событие для user2 при offline-presence; got={notify_events!r}"
    )
    payload = notify_events[0]["payload"]
    assert payload["service"] == "sync"
    assert payload["kind"] == "sync_new_message"
    assert payload.get("data", {}).get("channel_id") == channel_id


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(60)
async def test_notify_user_skipped_when_channel_muted(
    sync_service,
    sync_worker,
    sync_auth_token,
    sync_auth_token_user2,
    sync_database: None,
    company_id: str,
    unique_id: str,
    platform_events_listener: PlatformEventsReceive,
) -> None:
    """Mute канала у user2 → notify-push не приходит даже при offline-presence."""
    user2_id = Principal(sync_auth_token_user2).user_id
    await wait_sync_ws_offline(user2_id, company_id=company_id)

    async with http_owner(sync_auth_token) as http:
        channel_id = await create_topic_channel_via_http(
            http,
            company_id=company_id,
            unique_id=unique_id,
            suffix="mute",
            channel_name="mute_ch",
        )
        await add_member_via_http(http, channel_id=channel_id, user_id=user2_id)

    async with http_owner(sync_auth_token_user2) as http_user2:
        mr = await http_user2.patch(
            f"/sync/api/v1/channels/{channel_id}/notification-settings",
            json={"notifications_muted": True},
        )
        assert mr.status_code == 200, mr.text

    async with http_owner(sync_auth_token) as http:
        await send_text_message(
            http,
            channel_id=channel_id,
            text=f"muted {unique_id}",
        )

    notify_events = await platform_events_listener(
        "notify/sync/sync_new_message_received",
        user2_id,
        4.0,
    )
    assert notify_events == [], (
        f"notify-push для user2 не должен прийти при muted-канале; got={notify_events!r}"
    )


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(60)
async def test_mention_notification_delivered_even_with_sync_ws_presence(
    sync_service,
    sync_worker,
    sync_auth_token,
    sync_auth_token_user2,
    sync_database: None,
    company_id: str,
    unique_id: str,
    platform_events_listener: PlatformEventsReceive,
) -> None:
    """Mention уведомления НЕ пропускаются по sync presence (см. sync.mdc)."""
    user2_id = Principal(sync_auth_token_user2).user_id

    async with http_owner(sync_auth_token) as http:
        channel_id = await create_topic_channel_via_http(
            http,
            company_id=company_id,
            unique_id=unique_id,
            suffix="ment",
            channel_name="ment_ch",
        )
        await add_member_via_http(http, channel_id=channel_id, user_id=user2_id)

    async with connect_ws(sync_auth_token_user2) as _ws_user2:
        await wait_sync_ws_online(user2_id, company_id=company_id)
        async with http_owner(sync_auth_token) as http:
            await send_text_message(
                http,
                channel_id=channel_id,
                text=f"hi @{user2_id} {unique_id}",
                mentioned_user_ids=[user2_id],
            )

        notify_events = await platform_events_listener(
            "notify/sync/mention_received",
            user2_id,
            10.0,
            match=lambda payload: payload.get("data", {}).get("channel_id") == channel_id,
        )

    assert len(notify_events) >= 1, (
        f"ожидалось mention-уведомление user2 при онлайн-presence; got={notify_events!r}"
    )
    payload = notify_events[0]["payload"]
    assert payload["service"] == "sync"
    assert payload["kind"] == "mention"
    assert payload.get("data", {}).get("channel_id") == channel_id


@pytest.mark.asyncio
@pytest.mark.real_taskiq
@pytest.mark.timeout(90)
async def test_cascade_member_without_row_muted_by_default_but_mention_breaks_through(
    sync_service,
    sync_worker,
    sync_client,
    sync_auth_token,
    sync_database: None,
    company_id: str,
    unique_id: str,
    platform_events_listener: PlatformEventsReceive,
) -> None:
    """Каскадный участник без member-строки: обычное уведомление не идёт
    (muted по умолчанию), mention — пробивается (sync.mdc)."""
    from tests.sync.api._helpers import make_company_user

    guest_company_id, guest_user_id, guest_headers = await make_company_user(
        unique_id, "cascnotify"
    )
    guest_subdomain = f"cascnotify-{unique_id}".replace("_", "-")

    async with http_owner(sync_auth_token) as http:
        channel_id = await create_topic_channel_via_http(
            http,
            company_id=company_id,
            unique_id=unique_id,
            suffix="cmute",
            channel_name="cmute_ch",
        )
        gr = await http.put(
            f"/sync/api/v1/channels/{channel_id}/company-grants",
            json={"subdomains": [guest_subdomain]},
        )
        assert gr.status_code == 200, gr.text

    from apps.sync.models.channel_member import SyncChannelMember

    assert await SyncChannelMember.find_membership(channel_id, guest_user_id) is None, (
        "тест про каскадного участника БЕЗ member-строки"
    )

    await wait_sync_ws_offline(guest_user_id, company_id=guest_company_id)

    # Обычное сообщение: notify-push каскадному участнику НЕ публикуется.
    async with http_owner(sync_auth_token) as http:
        await send_text_message(
            http,
            channel_id=channel_id,
            text=f"cascade ordinary {unique_id}",
        )
    ordinary_events = await platform_events_listener(
        "notify/sync/sync_new_message_received",
        guest_user_id,
        5.0,
    )
    assert ordinary_events == [], (
        f"каскадный участник без строки muted по умолчанию; got={ordinary_events!r}"
    )

    # Mention: пробивается даже без member-строки.
    async with http_owner(sync_auth_token) as http:
        await send_text_message(
            http,
            channel_id=channel_id,
            text=f"hi @{guest_user_id} {unique_id}",
            mentioned_user_ids=[guest_user_id],
        )
    mention_events = await platform_events_listener(
        "notify/sync/mention_received",
        guest_user_id,
        10.0,
        match=lambda payload: payload.get("data", {}).get("channel_id") == channel_id,
    )
    assert len(mention_events) >= 1, (
        f"mention обязан пробиваться каскадному участнику; got={mention_events!r}"
    )
    assert mention_events[0]["payload"].get("data", {}).get("channel_id") == channel_id

    # После чтения появляется строка настроек. Участник живёт в другой компании,
    # и запрос presence от его имени в tenant канала привёл бы к 403.
    read = await sync_client.post(f"/sync/api/v1/channels/{channel_id}/read", headers=guest_headers)
    assert read.status_code == 204, read.text
    async with http_owner(sync_auth_token) as http:
        sent = await send_text_message(http, channel_id=channel_id, text=f"after read {unique_id}")
    delivered = await platform_events_listener(
        "notify/sync/sync_new_message_received", guest_user_id, 10.0,
        match=lambda payload: payload.get("data", {}).get("message_id") == sent["message_id"],
    )
    assert len(delivered) == 1
    assert delivered[0]["company_id"] == guest_company_id
    assert delivered[0]["payload"]["action_url"] == f"/sync/c/{channel_id}?message={sent['message_id']}"
