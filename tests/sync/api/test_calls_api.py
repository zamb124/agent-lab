"""Интеграционные HTTP тесты REST API звонков.

Использует реальный sync ASGI + реальную БД. Без моков.
"""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

import pytest
from httpx2 import ASGITransport, AsyncClient

from apps.sync.models.call import SyncCall
from apps.sync.models.meetings import SyncCallRecording
from apps.sync.services.livekit_client import livekit_client
from core.utils.time import utcnow
from core.websocket import WsCommandError
from tests.sync.api._helpers import seed_namespace_via_repo
from tests.sync.conftest import require_sync_di
from tests.sync.employee_rtc import enable_microphone_and_camera, livekit_room


@pytest.mark.asyncio
async def test_create_call_link_requires_auth(
    sync_client,
    sync_database: None,
) -> None:
    r = await sync_client.post(
        "/sync/api/v1/calls/links",
        json={"channel_id": "fake", "call_type": "video"},
    )
    assert r.status_code in (401, 403)


@pytest.mark.asyncio
async def test_create_call_link_invalid_channel(
    sync_client,
    sync_auth_headers,
    sync_database: None,
) -> None:
    """Несуществующий канал → 403 (нет доступа)."""
    r = await sync_client.post(
        "/sync/api/v1/calls/links",
        headers=sync_auth_headers,
        json={"channel_id": "nonexistent_channel_id", "call_type": "video"},
    )
    assert r.status_code == 403


@pytest.mark.asyncio
async def test_join_nonexistent_link_returns_404(
    sync_client,
    sync_database: None,
) -> None:
    """Несуществующая ссылка → 404."""
    r = await sync_client.get("/sync/api/v1/calls/join/nonexistent_token_xyz_abc")
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_join_link_post_without_guest_name_returns_error(
    sync_client,
    sync_database: None,
) -> None:
    """POST на join без тела и без auth → 404 (ссылка не найдена)."""
    r = await sync_client.post("/sync/api/v1/calls/join/nonexistent_token_abc")
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_get_call_not_found(
    sync_client,
    sync_auth_headers,
    sync_database: None,
) -> None:
    """Несуществующий call_id → 404."""
    r = await sync_client.get(
        "/sync/api/v1/calls/nonexistent_call_id",
        headers=sync_auth_headers,
    )
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_full_link_flow(
    sync_client,
    sync_auth_headers,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    """
    Полный flow: создание namespace → channel → ссылка → публичное чтение info.
    """
    namespace = f"ns_{unique_id}_call"
    await seed_namespace_via_repo(require_sync_di(), company_id, namespace)

    ch_r = await sync_client.post(
        "/sync/api/v1/channels/",
        headers=sync_auth_headers,
        json={"name": "CallTestChannel", "type": "topic", "namespace": namespace},
    )
    assert ch_r.status_code == 201
    channel_id = ch_r.json()["channel_id"]

    link_r = await sync_client.post(
        "/sync/api/v1/calls/links",
        headers=sync_auth_headers,
        json={"channel_id": channel_id, "call_type": "video", "ttl_hours": 1},
    )
    assert link_r.status_code == 201
    link_data = link_r.json()
    assert "link_token" in link_data
    assert "join_url" in link_data
    assert link_data["channel_id"] == channel_id
    join_url = link_data["join_url"]
    assert "/l/" in join_url
    assert link_data["call_type"] == "video"

    token = link_data["link_token"]
    info_r = await sync_client.get(f"/sync/api/v1/calls/join/{token}")
    assert info_r.status_code == 200
    info = info_r.json()
    assert info["link_token"] == token
    assert info["call_type"] == "video"
    assert info["channel_name"] == "CallTestChannel"


@pytest.mark.asyncio
async def test_join_link_flow_registered_and_guest(
    sync_client,
    sync_auth_headers,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    """
    Полный flow: registered join + guest join + livekit token endpoint.

    Один space/channel/link создаётся один раз — оба входа переиспользуют
    одну LiveKit комнату. Умещается в 5s: одна пара TaskIQ-вызовов + LiveKit.
    """
    namespace = f"ns_{unique_id}_join"
    await seed_namespace_via_repo(require_sync_di(), company_id, namespace)

    ch_r = await sync_client.post(
        "/sync/api/v1/channels/",
        headers=sync_auth_headers,
        json={"name": "JoinFlowChannel", "type": "topic", "namespace": namespace},
    )
    assert ch_r.status_code == 201
    channel_id = ch_r.json()["channel_id"]

    link_r = await sync_client.post(
        "/sync/api/v1/calls/links",
        headers=sync_auth_headers,
        json={"channel_id": channel_id, "call_type": "video", "ttl_hours": 1},
    )
    assert link_r.status_code == 201
    token = link_r.json()["link_token"]

    # Зарегистрированный пользователь
    join_reg = await sync_client.post(
        f"/sync/api/v1/calls/join/{token}",
        headers=sync_auth_headers,
    )
    assert join_reg.status_code == 200
    reg_data = join_reg.json()
    assert reg_data["mode"] == "sfu"
    assert reg_data["call_type"] == "video"
    assert not reg_data["participant_identity"].startswith("guest:")
    assert reg_data["meeting_admin_user_id"] == reg_data["participant_identity"]
    call_id = reg_data["call_id"]

    # Гость переиспользует ту же комнату
    join_guest = await sync_client.post(
        f"/sync/api/v1/calls/join/{token}",
        json={"guest_name": "Гость"},
    )
    assert join_guest.status_code == 200
    guest_data = join_guest.json()
    assert guest_data["call_type"] == "video"
    assert guest_data["meeting_admin_user_id"] == reg_data["participant_identity"]
    assert guest_data["participant_identity"].startswith("guest:")
    assert guest_data["call_id"] == call_id

    # GET token через authenticated endpoint
    token_r = await sync_client.get(
        f"/sync/api/v1/calls/{call_id}/token",
        headers=sync_auth_headers,
    )
    assert token_r.status_code == 200
    assert token_r.headers["cache-control"] == "no-store"
    assert token_r.json()["direct_peer"] is None
    assert "token" in token_r.json()
    assert "livekit_url" in token_r.json()

    # Статус звонка
    call_r = await sync_client.get(
        f"/sync/api/v1/calls/{call_id}",
        headers=sync_auth_headers,
    )
    assert call_r.status_code == 200
    assert call_r.json()["status"] == "active"


@pytest.mark.asyncio
async def test_create_link_with_call_id_guest_joins_same_livekit_call(
    sync_client,
    sync_auth_headers,
    sync_database: None,
    sync_user_id: str,
    company_id: str,
    unique_id: str,
) -> None:
    """Ссылка с call_id (как из оверлея) — гость попадает в тот же звонок, без комнаты link-*."""
    namespace = f"ns_{unique_id}_linkatt"
    await seed_namespace_via_repo(require_sync_di(), company_id, namespace)

    ch_r = await sync_client.post(
        "/sync/api/v1/channels/",
        headers=sync_auth_headers,
        json={"name": "LinkAttachCh", "type": "topic", "namespace": namespace},
    )
    assert ch_r.status_code == 201
    channel_id = ch_r.json()["channel_id"]

    existing_call_id = uuid4().hex
    room_name = f"call-{uuid4().hex[:16]}"
    _ = await SyncCall.objects.create(
        instance=SyncCall(
            call_id=existing_call_id,
            company_id=company_id,
            channel_id=channel_id,
            mode="sfu",
            call_type="video",
            status="active",
            livekit_room_name=room_name,
            started_at=datetime.now(UTC),
            created_by_user_id=sync_user_id,
        )
    )

    link_r = await sync_client.post(
        "/sync/api/v1/calls/links",
        headers=sync_auth_headers,
        json={
            "channel_id": channel_id,
            "call_type": "video",
            "ttl_hours": 1,
            "call_id": existing_call_id,
        },
    )
    assert link_r.status_code == 201
    token = link_r.json()["link_token"]

    guest = await sync_client.post(
        f"/sync/api/v1/calls/join/{token}",
        json={"guest_name": "Гость"},
    )
    assert guest.status_code == 200
    body = guest.json()
    assert body["call_id"] == existing_call_id


@pytest.mark.asyncio
async def test_create_link_call_id_wrong_channel_returns_400(
    sync_client,
    sync_auth_headers,
    sync_database: None,
    sync_user_id: str,
    company_id: str,
    unique_id: str,
) -> None:
    namespace = f"ns_{unique_id}_linkwrong"
    await seed_namespace_via_repo(require_sync_di(), company_id, namespace)

    ch1 = await sync_client.post(
        "/sync/api/v1/channels/",
        headers=sync_auth_headers,
        json={"name": "ChOne", "type": "topic", "namespace": namespace},
    )
    ch2 = await sync_client.post(
        "/sync/api/v1/channels/",
        headers=sync_auth_headers,
        json={"name": "ChTwo", "type": "topic", "namespace": namespace},
    )
    assert ch1.status_code == 201 and ch2.status_code == 201
    channel_a = ch1.json()["channel_id"]
    channel_b = ch2.json()["channel_id"]

    call_id = uuid4().hex
    _ = await SyncCall.objects.create(
        instance=SyncCall(
            call_id=call_id,
            company_id=company_id,
            channel_id=channel_a,
            mode="sfu",
            call_type="video",
            status="active",
            livekit_room_name=f"call-{uuid4().hex[:16]}",
            started_at=datetime.now(UTC),
            created_by_user_id=sync_user_id,
        )
    )

    bad = await sync_client.post(
        "/sync/api/v1/calls/links",
        headers=sync_auth_headers,
        json={"channel_id": channel_b, "call_type": "video", "ttl_hours": 1, "call_id": call_id},
    )
    assert bad.status_code == 400


@pytest.mark.asyncio
async def test_short_join_url_redirects_to_sync_join(
    sync_client,
    frontend_app,
    sync_auth_headers,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    """GET /l/{code} на frontend (shared БД) отдаёт 303 на /sync/join/{link_token}."""
    namespace = f"ns_{unique_id}_short"
    await seed_namespace_via_repo(require_sync_di(), company_id, namespace)
    ch_r = await sync_client.post(
        "/sync/api/v1/channels/",
        headers=sync_auth_headers,
        json={"name": "ShortLinkCh", "type": "topic", "namespace": namespace},
    )
    assert ch_r.status_code == 201
    link_r = await sync_client.post(
        "/sync/api/v1/calls/links",
        headers=sync_auth_headers,
        json={"channel_id": ch_r.json()["channel_id"], "call_type": "video", "ttl_hours": 1},
    )
    assert link_r.status_code == 201
    link_data = link_r.json()
    token = link_data["link_token"]
    parsed = urlparse(link_data["join_url"])
    short_path = parsed.path
    assert short_path.startswith("/l/")

    transport = ASGITransport(app=frontend_app)
    async with AsyncClient(
        transport=transport, base_url="http://testserver", follow_redirects=False
    ) as fe:
        res = await fe.get(short_path)
    assert res.status_code == 303
    loc = res.headers.get("location")
    assert loc is not None
    loc_parsed = urlparse(loc)
    assert loc_parsed.path.endswith(f"/sync/join/{token}")
    qs = parse_qs(loc_parsed.query)
    assert qs.get("company_id", [None])[0] == company_id


@pytest.mark.asyncio
async def test_persistent_link_joins_invited_room(
    sync_client,
    sync_auth_headers,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    """Приглашение и постоянная ссылка ведут в одну комнату. Согласие гостя связано с его подключением."""
    namespace = f"ns_{unique_id}_invlk"
    await seed_namespace_via_repo(require_sync_di(), company_id, namespace)
    ch_r = await sync_client.post(
        "/sync/api/v1/channels/",
        headers=sync_auth_headers,
        json={"name": "InviteLkCh", "type": "topic", "namespace": namespace},
    )
    assert ch_r.status_code == 201
    channel_id = ch_r.json()["channel_id"]

    link_r = await sync_client.post(
        "/sync/api/v1/calls/links",
        headers=sync_auth_headers,
        json={"channel_id": channel_id, "call_type": "video", "ttl_hours": 2},
    )
    assert link_r.status_code == 201
    token = link_r.json()["link_token"]

    inv_r = await sync_client.post(
        "/sync/api/v1/calls/invite",
        headers=sync_auth_headers,
        json={"channel_id": channel_id},
    )
    assert inv_r.status_code == 200
    call_id = inv_r.json()["call_id"]
    get_r = await sync_client.get(
        f"/sync/api/v1/calls/{call_id}",
        headers=sync_auth_headers,
    )
    assert get_r.status_code == 200
    room = get_r.json()["livekit_room_name"]
    assert room.startswith("call-") and token[:16] not in room
    guest = await sync_client.post(
        f"/sync/api/v1/calls/join/{token}", json={"guest_name": "Guest"}
    )
    assert guest.status_code == 200 and guest.json()["call_id"] == call_id
    bundle = guest.json()
    assert guest.headers["cache-control"] == "no-store"
    request_id = uuid4()
    di = require_sync_di()
    lk = livekit_client(di.call_recording_service.calls, di.billing_service)
    call = await SyncCall.require_call(call_id)
    endpoint = f"/sync/api/v1/calls/join/{call_id}/device"
    owner = (await sync_client.get(
        f"/sync/api/v1/calls/{call_id}/token", headers=sync_auth_headers,
    )).raise_for_status().json()
    async with (
        livekit_room(di.call_recording_service.calls.livekit_url, owner["token"]) as host,
        livekit_room(di.call_recording_service.calls.livekit_url, bundle["livekit_token"]) as connected,
    ):
        expected = {"admin": call.created_by_user_id, "recording_id": None}
        assert json.loads(connected.metadata) == expected
        # Simulate the last process dying between the SQL write and the metadata update.
        await lk.set_room_status(room, "previous-admin", "previous-recording")
        async with asyncio.timeout(5):
            while json.loads(connected.metadata)["admin"] != "previous-admin":
                await asyncio.sleep(0.05)
        await di.call_service.reconcile(call_id)
        async with asyncio.timeout(5):
            while json.loads(connected.metadata) != expected:
                await asyncio.sleep(0.05)
        repeated = await sync_client.get(f"/sync/api/v1/calls/{call_id}/token", headers=sync_auth_headers)
        assert repeated.status_code == 409
        repeated_link = await sync_client.post(f"/sync/api/v1/calls/join/{token}", headers=sync_auth_headers)
        assert repeated_link.status_code == 409
        before = await lk.participants(room)
        assert len(before) == 2 and all(not person.permission.can_publish for person in before)
        await enable_microphone_and_camera(sync_client, call_id, owner["device_proof"], host)
        device = {"participant_sid": connected.local_participant.sid, "proof": bundle["device_proof"]}
        wrong = await sync_client.post(endpoint, json={**device, "action":"publish","recording_id":uuid4().hex})
        assert wrong.status_code == 409
        await enable_microphone_and_camera(sync_client, call_id, bundle["device_proof"], connected)
        after = await lk.participants(room)
        assert len(after) == 2 and all(person.permission.can_publish for person in after)
        approve = {**device, "action": "approve_recording", "request_id": str(request_id)}
        denied = await sync_client.post(
            f"/sync/api/v1/calls/{call_id}/recording/start?request_id={uuid4()}",
            headers=sync_auth_headers,
        )
        assert denied.status_code == 403
        assert (await sync_client.post(endpoint, json={**approve, "proof": "x"*43})).status_code == 403
        assert (await sync_client.post(endpoint, json={**approve, "participant_sid": "PA_other"})).status_code == 403
        assert (await sync_client.post(endpoint, json=approve)).status_code == 204
        with pytest.raises(WsCommandError, match="Missing recording approval"):
            await di.call_sessions.consume_approvals(call, uuid4(), lk)
        await di.call_sessions.consume_approvals(call, request_id, lk)
        with pytest.raises(WsCommandError, match="Missing recording approval"):
            await di.call_sessions.consume_approvals(call, request_id, lk)
        assert (await sync_client.post(endpoint, json={**device, "action": "leave"})).status_code == 204
    (await sync_client.post(f"/sync/api/v1/calls/{call_id}/hangup", headers=sync_auth_headers)).raise_for_status()


@pytest.mark.asyncio
async def test_recover_disconnected_device_once(
    sync_client, sync_auth_headers, sync_user_id: str, sync_database: None, company_id: str, unique_id: str,
) -> None:
    di = require_sync_di()
    namespace = await seed_namespace_via_repo(di, company_id, f"ns_{unique_id}_recovery")
    channel = (await sync_client.post(
        "/sync/api/v1/channels/", headers=sync_auth_headers,
        json={"name": "Recovery", "type": "topic", "namespace": namespace},
    )).raise_for_status().json()
    channel_id = channel["channel_id"]
    invite = (await sync_client.post(
        "/sync/api/v1/calls/invite", headers=sync_auth_headers, json={"channel_id": channel_id},
    )).raise_for_status().json()
    assert invite["mode"] == "sfu" and invite["status"] == "active"
    call_id = invite["call_id"]
    base = f"/sync/api/v1/calls/{call_id}"
    bundle = (await sync_client.get(f"{base}/token", headers=sync_auth_headers)).raise_for_status().json()
    assert bundle["direct_peer"] is None

    async def observe_missing() -> bool:
        return await di.call_sessions.absence_confirmed(
            call_id, sync_user_id, present=False, observed_at=utcnow().timestamp() - 65,
        )

    assert not await observe_missing()
    async with livekit_room(di.call_recording_service.calls.livekit_url, bundle["token"]) as connection:
        await enable_microphone_and_camera(sync_client, call_id, bundle["device_proof"], connection)
        no_media = await sync_client.post(f"{base}/recording/start", headers=sync_auth_headers)
        assert no_media.status_code == 409
        assert not await SyncCallRecording.list_by_created_at_desc_for_call(call_id)
        abandoned = SyncCallRecording(
            recording_id=uuid4().hex, call_id=call_id, channel_id=channel_id, company_id=company_id,
            namespace=namespace, status="requested", started_by_user_id=sync_user_id, started_at=utcnow(),
        )
        _ = await SyncCallRecording.set(abandoned)
        await di.call_service.reconcile(call_id)
        [failed] = await SyncCallRecording.list_by_created_at_desc_for_call(call_id)
        assert failed.status == "failed" and failed.ended_at is not None
        assert failed.provider_job_id is None and failed.error == "recording_start_unconfirmed"
        assert (await SyncCall.require_call(call_id)).status == "active"
    # Повторный вход сбросил прежнюю отметку. Два наблюдения после разрыва закрывают встречу.
    assert not await di.call_sessions.absence_confirmed(
        call_id, sync_user_id, present=False, observed_at=utcnow().timestamp(),
    )
    assert (await SyncCall.require_call(call_id)).status == "active"
    assert not await di.call_sessions.absence_confirmed(
        call_id, sync_user_id, present=True, observed_at=utcnow().timestamp(),
    )
    assert not await observe_missing()
    await di.call_service.reconcile(call_id)
    await di.call_service.reconcile(call_id)
    assert (await SyncCall.require_call(call_id)).status == "ended"
    assert (await sync_client.get(f"{base}/token", headers=sync_auth_headers)).status_code == 403
    feed = (await sync_client.get(
        f"/sync/api/v1/channels/{channel_id}/messages", headers=sync_auth_headers,
    )).raise_for_status().json()
    assert sorted(
        content["data"]["phase"] for message in feed["items"] for content in message["contents"]
        if content["type"] == "call/boundary" and content["data"]["call_id"] == call_id
    ) == ["ended", "started"]


@pytest.mark.asyncio
async def test_persistent_channel_link_create_twice_same_token(
    sync_client,
    sync_auth_headers,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    """Два POST /calls/links без call_id для одного канала — один и тот же link_token."""
    namespace = f"ns_{unique_id}_persist"
    await seed_namespace_via_repo(require_sync_di(), company_id, namespace)
    ch_r = await sync_client.post(
        "/sync/api/v1/channels/",
        headers=sync_auth_headers,
        json={"name": "PersistLinkCh", "type": "topic", "namespace": namespace},
    )
    assert ch_r.status_code == 201
    channel_id = ch_r.json()["channel_id"]

    body = {"channel_id": channel_id, "call_type": "video", "ttl_hours": 2}
    link_r1 = await sync_client.post(
        "/sync/api/v1/calls/links",
        headers=sync_auth_headers,
        json=body,
    )
    link_r2 = await sync_client.post(
        "/sync/api/v1/calls/links",
        headers=sync_auth_headers,
        json=body,
    )
    assert link_r1.status_code == 201
    assert link_r2.status_code == 201
    t1 = link_r1.json()["link_token"]
    t2 = link_r2.json()["link_token"]
    assert t1 == t2


@pytest.mark.asyncio
async def test_join_after_call_ended_new_call_new_livekit_room(
    sync_client,
    sync_auth_headers,
    sync_database: None,
    company_id: str,
    unique_id: str,
) -> None:
    """После ended следующий join создаёт новый SyncCall с новым livekit_room_name."""
    namespace = f"ns_{unique_id}_endedjoin"
    await seed_namespace_via_repo(require_sync_di(), company_id, namespace)
    ch_r = await sync_client.post(
        "/sync/api/v1/channels/",
        headers=sync_auth_headers,
        json={"name": "EndedJoinCh", "type": "topic", "namespace": namespace},
    )
    assert ch_r.status_code == 201
    channel_id = ch_r.json()["channel_id"]

    link_r = await sync_client.post(
        "/sync/api/v1/calls/links",
        headers=sync_auth_headers,
        json={"channel_id": channel_id, "call_type": "video", "ttl_hours": 2},
    )
    assert link_r.status_code == 201
    token = link_r.json()["link_token"]

    join1 = await sync_client.post(
        f"/sync/api/v1/calls/join/{token}",
        json={"guest_name": "Гость1"},
    )
    assert join1.status_code == 200
    call_id1 = join1.json()["call_id"]

    call1_r = await sync_client.get(
        f"/sync/api/v1/calls/{call_id1}",
        headers=sync_auth_headers,
    )
    assert call1_r.status_code == 200
    room_name = call1_r.json()["livekit_room_name"]
    assert isinstance(room_name, str) and room_name != ""

    if not isinstance(call_id1, str) or call_id1 == "":
        raise TypeError("call_id must be a non-empty string")
    await SyncCall.mark_call_status(call_id1, "ended", ended_at=datetime.now(UTC))

    join2 = await sync_client.post(
        f"/sync/api/v1/calls/join/{token}",
        json={"guest_name": "Гость2"},
    )
    assert join2.status_code == 200
    call_id2 = join2.json()["call_id"]
    assert call_id2 != call_id1

    call2_r = await sync_client.get(
        f"/sync/api/v1/calls/{call_id2}",
        headers=sync_auth_headers,
    )
    assert call2_r.status_code == 200
    assert call2_r.json()["livekit_room_name"] != room_name
