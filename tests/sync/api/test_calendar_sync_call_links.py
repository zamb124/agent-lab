"""
Создание календарных ссылок Sync и список scheduled (GET /calls/links/scheduled).

Реальный sync ASGI, PostgreSQL, без моков внутренних компонентов.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import urlparse
from uuid import uuid4

import pytest

from apps.sync.constants import CHANNEL_TYPE_CALENDAR_MEETING
from apps.sync.models.call_link import SyncCallLink


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_calendar_call_link_create_list_meetings_scheduled_detail_and_duplicate(
    sync_client,
    sync_auth_headers,
    sync_database: None,
    unique_id: str,
) -> None:
    event_id = f"cal_evt_{unique_id}"
    start = datetime.now(UTC) + timedelta(days=2)
    end = start + timedelta(hours=1)
    body = {
        "calendar_event_id": event_id,
        "scheduled_title": f"Scheduled {unique_id}",
        "scheduled_start_at": start.isoformat(),
        "scheduled_end_at": end.isoformat(),
        "calendar_member_user_ids": [],
        "call_type": "video",
    }
    create = await sync_client.post(
        "/sync/api/v1/calls/links",
        headers=sync_auth_headers,
        json=body,
    )
    assert create.status_code == 201, create.text
    created = create.json()
    token = created["link_token"]
    assert created["calendar_event_id"] == event_id
    join_path = urlparse(created["join_url"]).path
    assert join_path.startswith("/l/")
    assert len(join_path) > len("/l/")

    dup = await sync_client.post(
        "/sync/api/v1/calls/links",
        headers=sync_auth_headers,
        json=body,
    )
    assert dup.status_code == 409

    info = await sync_client.get(f"/sync/api/v1/calls/join/{token}")
    assert info.status_code == 200
    assert info.json()["link_token"] == token

    scheduled_list = await sync_client.get(
        "/sync/api/v1/calls/links/scheduled",
        headers=sync_auth_headers,
        params={
            "start_at": (start - timedelta(hours=1)).isoformat(),
            "end_at": (end + timedelta(hours=1)).isoformat(),
        },
    )
    assert scheduled_list.status_code == 200
    scheduled_payload = scheduled_list.json()
    row = next(
        (r for r in scheduled_payload["items"] if r.get("calendar_event_id") == event_id), None
    )
    assert row is not None
    assert row["link_token"] == token
    assert row["join_url"] is not None
    ids = await sync_client.get(
        "/sync/api/v1/calls/links/scheduled", headers=sync_auth_headers,
        params={"start_at":start.isoformat(), "end_at":end.isoformat(), "ids_only":"true"},
    )
    assert ids.status_code == 200 and event_id in ids.json()["items"]
    assert token not in ids.text and "join_url" not in ids.text
    following = await sync_client.get(
        "/sync/api/v1/calls/links/scheduled", headers=sync_auth_headers,
        params={"start_at":end.isoformat(), "end_at":(end+timedelta(hours=1)).isoformat(), "ids_only":"true"},
    )
    assert following.status_code == 200 and event_id not in following.json()["items"]


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_calendar_call_link_patch_updates_window(
    sync_client,
    sync_auth_headers,
    sync_database: None,
    unique_id: str,
) -> None:
    event_id = f"cal_patch_{unique_id}"
    start = datetime.now(UTC) + timedelta(days=3)
    end = start + timedelta(hours=1)
    create = await sync_client.post(
        "/sync/api/v1/calls/links",
        headers=sync_auth_headers,
        json={
            "calendar_event_id": event_id,
            "scheduled_title": f"Before {unique_id}",
            "scheduled_start_at": start.isoformat(),
            "scheduled_end_at": end.isoformat(),
            "calendar_member_user_ids": [],
        },
    )
    assert create.status_code == 201
    token = create.json()["link_token"]

    rescheduled_start = start + timedelta(hours=2)
    rescheduled_end = rescheduled_start + timedelta(hours=2)
    patch = await sync_client.patch(
        f"/sync/api/v1/calls/links/{token}",
        headers=sync_auth_headers,
        json={
            "scheduled_title": f"After {unique_id}",
            "scheduled_start_at": rescheduled_start.isoformat(),
            "scheduled_end_at": rescheduled_end.isoformat(),
        },
    )
    assert patch.status_code == 200
    patched = patch.json()
    assert patched["title"] == f"After {unique_id}"
    assert urlparse(patched["join_url"]).path.startswith("/l/")


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_calendar_call_link_delete_removes_join_and_channel(
    sync_client,
    sync_auth_headers,
    sync_database: None,
    unique_id: str,
) -> None:
    event_id = f"cal_del_{unique_id}"
    start = datetime.now(UTC) + timedelta(days=4)
    end = start + timedelta(hours=1)
    create = await sync_client.post(
        "/sync/api/v1/calls/links",
        headers=sync_auth_headers,
        json={
            "calendar_event_id": event_id,
            "scheduled_title": f"Del {unique_id}",
            "scheduled_start_at": start.isoformat(),
            "scheduled_end_at": end.isoformat(),
            "calendar_member_user_ids": [],
        },
    )
    assert create.status_code == 201
    token = create.json()["link_token"]
    channel_id = create.json()["channel_id"]

    delete = await sync_client.delete(
        f"/sync/api/v1/calls/links/{token}",
        headers=sync_auth_headers,
    )
    assert delete.status_code == 204

    gone = await sync_client.get(f"/sync/api/v1/calls/join/{token}")
    assert gone.status_code == 404

    listed = await sync_client.get("/sync/api/v1/channels/", headers=sync_auth_headers)
    assert listed.status_code == 200
    channel_ids = {item["channel_id"] for item in listed.json()["items"]}
    assert channel_id not in channel_ids


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_calendar_call_link_patch_syncs_channel_members(
    sync_client,
    sync_auth_headers,
    sync_user2_id: str,
    sync_database: None,
    unique_id: str,
) -> None:
    event_id = f"cal_mem_{unique_id}"
    start = datetime.now(UTC) + timedelta(days=6)
    end = start + timedelta(hours=1)
    create = await sync_client.post(
        "/sync/api/v1/calls/links",
        headers=sync_auth_headers,
        json={
            "calendar_event_id": event_id,
            "scheduled_title": f"Members {unique_id}",
            "scheduled_start_at": start.isoformat(),
            "scheduled_end_at": end.isoformat(),
            "calendar_member_user_ids": [],
        },
    )
    assert create.status_code == 201, create.text
    token = create.json()["link_token"]
    channel_id = create.json()["channel_id"]

    mem0 = await sync_client.get(
        f"/sync/api/v1/channels/{channel_id}/members",
        headers=sync_auth_headers,
    )
    assert mem0.status_code == 200
    mem0_payload = mem0.json()
    assert "items" in mem0_payload
    ids0 = {row["user_id"] for row in mem0_payload["items"]}
    assert len(ids0) == 1

    patch_add = await sync_client.patch(
        f"/sync/api/v1/calls/links/{token}",
        headers=sync_auth_headers,
        json={"calendar_member_user_ids": [sync_user2_id]},
    )
    assert patch_add.status_code == 200, patch_add.text
    mem1 = await sync_client.get(
        f"/sync/api/v1/channels/{channel_id}/members",
        headers=sync_auth_headers,
    )
    assert mem1.status_code == 200
    mem1_payload = mem1.json()
    assert "items" in mem1_payload
    ids1 = {row["user_id"] for row in mem1_payload["items"]}
    assert sync_user2_id in ids1
    assert len(ids1) == 2

    patch_clear = await sync_client.patch(
        f"/sync/api/v1/calls/links/{token}",
        headers=sync_auth_headers,
        json={"calendar_member_user_ids": []},
    )
    assert patch_clear.status_code == 200, patch_clear.text
    mem2 = await sync_client.get(
        f"/sync/api/v1/channels/{channel_id}/members",
        headers=sync_auth_headers,
    )
    assert mem2.status_code == 200
    mem2_payload = mem2.json()
    assert "items" in mem2_payload
    ids2 = {row["user_id"] for row in mem2_payload["items"]}
    assert sync_user2_id not in ids2
    assert len(ids2) == 1


@pytest.mark.asyncio
@pytest.mark.timeout(120)
async def test_calendar_channel_type_is_calendar_meeting(
    sync_client,
    sync_auth_headers,
    sync_database: None,
    unique_id: str,
) -> None:
    event_id = f"cal_ch_{unique_id}"
    start = datetime.now(UTC) + timedelta(days=5)
    end = start + timedelta(hours=1)
    create = await sync_client.post(
        "/sync/api/v1/calls/links",
        headers=sync_auth_headers,
        json={
            "calendar_event_id": event_id,
            "scheduled_title": f"Ch {unique_id}",
            "scheduled_start_at": start.isoformat(),
            "scheduled_end_at": end.isoformat(),
            "calendar_member_user_ids": [],
        },
    )
    assert create.status_code == 201
    channel_id = create.json()["channel_id"]

    listed = await sync_client.get("/sync/api/v1/channels/", headers=sync_auth_headers)
    assert listed.status_code == 200
    row = next((c for c in listed.json()["items"] if c["channel_id"] == channel_id), None)
    assert row is not None
    assert row["type"] == CHANNEL_TYPE_CALENDAR_MEETING


@pytest.mark.asyncio
@pytest.mark.parametrize("private", [False, True])
async def test_support_uses_separate_meeting_and_rejects_an_old_public_link(
    sync_client, sync_auth_headers, sync_user_id, private: bool,
) -> None:
    result = await sync_client.post(
        "/sync/api/v1/support/resolve", headers=sync_auth_headers, json={"private": private},
    )
    assert result.status_code == 200, result.text
    channel = result.json()
    channel_id = channel["channel_id"]
    for path in ("invite", "links"):
        denied = await sync_client.post(
            f"/sync/api/v1/calls/{path}", headers=sync_auth_headers, json={"channel_id": channel_id},
        )
        assert denied.status_code == 403, denied.text

    token = uuid4().hex
    _ = await SyncCallLink.set(SyncCallLink(
        link_token=token, channel_id=channel_id, company_id=channel["company_id"],
        created_by_user_id=sync_user_id, expires_at=datetime.now(UTC) + timedelta(days=1),
        is_persistent_channel_link=True,
    ))
    address = f"/sync/api/v1/calls/join/{token}"
    info = await sync_client.get(address)
    assert info.status_code == 404 and channel_id not in info.text, info.text
    guest = await sync_client.post(address, json={"guest_name": "Guest"})
    assert guest.status_code == 404 and channel_id not in guest.text, guest.text
