"""
Покрытие backend-функций платформенного календаря (без внешних интеграций).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from core.calendar.service import CalendarService
from tests.fixtures.calendar_days import CALENDAR_DAYS, CalendarDay


def _range_window() -> tuple[str, str]:
    now = datetime.now(timezone.utc)
    return (
        (now - timedelta(days=30)).isoformat(),
        (now + timedelta(days=30)).isoformat(),
    )


@pytest.mark.parametrize(
    "calendar_day",
    [pytest.param(None, id="meeting"), *(
        pytest.param(day, id=day.zone) for day in CALENDAR_DAYS if day.start is not None
    )],
)
@pytest.mark.asyncio
async def test_calendar_event_crud_and_filters(
    unique_id: str,
    frontend_client,
    auth_headers_system,
    calendar_day: CalendarDay | None,
) -> None:
    if calendar_day is None:
        start_at = datetime.now(timezone.utc) + timedelta(hours=2)
        end_at = start_at + timedelta(hours=1)
        zone, offsets = "UTC", (0, 0)
    else:
        assert calendar_day.start and calendar_day.end and calendar_day.offsets
        start_at = datetime.fromisoformat(calendar_day.start)
        end_at = datetime.fromisoformat(calendar_day.end)
        zone, offsets = calendar_day.zone, calendar_day.offsets
    create_payload = {
        "title": f"Calendar CRUD {unique_id}",
        "kind": "event",
        "source": "platform",
        "mailbox_binding_id": f"mailbind_cal_{unique_id}",
        "source_id": None,
        "namespace": "tests",
        "description": "Initial description",
        "location": "Room 101",
        "status": "confirmed",
        "timezone": zone,
        "zone_offsets_seconds": offsets,
        "all_day": calendar_day is not None,
        "start_at": start_at.isoformat(),
        "end_at": end_at.isoformat(),
        "attendees": [] if calendar_day else [{"email": f"user-{unique_id}@example.com"}],
        "recurrence_rule": None,
        "recurrence_id": None,
        "series_id": None,
        "deep_link": "/sync",
        "metadata": {"case": unique_id},
    }
    create_response = await frontend_client.post(
        "/frontend/api/calendar/events",
        json=create_payload,
        headers=auth_headers_system,
    )
    assert create_response.status_code == 200
    created_event = create_response.json()
    event_id = created_event["event_id"]

    update_payload = {**create_payload, "title": f"Calendar CRUD updated {unique_id}", "location": "Room 202"}
    update_response = await frontend_client.put(
        f"/frontend/api/calendar/events/{event_id}",
        json=update_payload,
        headers=auth_headers_system,
    )
    assert update_response.status_code == 200
    updated_event = update_response.json()
    assert updated_event["title"] == f"Calendar CRUD updated {unique_id}"
    assert updated_event["location"] == "Room 202"
    assert updated_event["event_id"] == event_id

    list_start, list_end = start_at.isoformat(), end_at.isoformat()
    list_response = await frontend_client.post(
        "/frontend/api/calendar/events/list",
        json={
            "start_at": list_start,
            "end_at": list_end,
            "include_sources": ["platform"],
            "limit": 2000,
        },
        headers=auth_headers_system,
    )
    assert list_response.status_code == 200
    list_data = list_response.json()
    events = list_data["events"]
    (saved,) = [item for item in events if item["event_id"] == event_id]
    assert saved["timezone"] == zone
    assert saved["all_day"] == create_payload["all_day"]
    assert "zone_offsets_seconds" not in saved
    assert datetime.fromisoformat(saved["start_at"]) == start_at
    assert datetime.fromisoformat(saved["end_at"]) == end_at

    delete_response = await frontend_client.delete(
        f"/frontend/api/calendar/events/{event_id}",
        headers=auth_headers_system,
    )
    assert delete_response.status_code == 200
    assert delete_response.json()["success"] is True

    after_delete = await frontend_client.post(
        "/frontend/api/calendar/events/list",
        json={
            "start_at": list_start,
            "end_at": list_end,
            "include_sources": ["platform"],
            "limit": 2000,
        },
        headers=auth_headers_system,
    )
    assert after_delete.status_code == 200
    event_ids = {item["event_id"] for item in after_delete.json()["events"]}
    assert event_id not in event_ids


@pytest.mark.asyncio
async def test_calendar_platform_kind_event_has_no_sync_link_metadata(
    unique_id: str,
    frontend_client,
    auth_headers_system,
) -> None:
    now = datetime.now(timezone.utc)
    response = await frontend_client.post(
        "/frontend/api/calendar/events",
        json={
            "title": f"plain event {unique_id}",
            "kind": "event",
            "source": "platform",
        "mailbox_binding_id": f"mailbind_cal_{unique_id}",
            "source_id": None,
            "namespace": None,
            "description": None,
            "location": None,
            "status": "confirmed",
            "timezone": "UTC",
            "all_day": False,
            "start_at": (now + timedelta(hours=4)).isoformat(),
            "end_at": (now + timedelta(hours=5)).isoformat(),
            "attendees": [],
            "recurrence_rule": None,
            "recurrence_id": None,
            "series_id": None,
            "deep_link": None,
            "metadata": {},
        },
        headers=auth_headers_system,
    )
    assert response.status_code == 200
    body = response.json()
    meta = body.get("metadata") or {}
    assert not meta.get("sync_link_token")
    assert meta.get("sync_meeting") not in ("1", 1)
    assert body.get("deep_link") in (None, "")


@pytest.mark.asyncio
async def test_calendar_rejects_invalid_time_ranges(
    unique_id: str,
    frontend_client,
    auth_headers_system,
) -> None:
    now = datetime.now(timezone.utc)
    invalid_event_response = await frontend_client.post(
        "/frontend/api/calendar/events",
        json={
            "title": f"Invalid range {unique_id}",
            "kind": "event",
            "source": "platform",
        "mailbox_binding_id": f"mailbind_cal_{unique_id}",
            "source_id": None,
            "namespace": None,
            "description": None,
            "location": None,
            "status": "confirmed",
            "timezone": "UTC",
            "all_day": False,
            "start_at": (now + timedelta(hours=3)).isoformat(),
            "end_at": (now + timedelta(hours=2)).isoformat(),
            "attendees": [],
            "recurrence_rule": None,
            "recurrence_id": None,
            "series_id": None,
            "deep_link": None,
            "metadata": {},
        },
        headers=auth_headers_system,
    )
    assert invalid_event_response.status_code == 400

    invalid_list_response = await frontend_client.post(
        "/frontend/api/calendar/events/list",
        json={
            "start_at": (now + timedelta(days=1)).isoformat(),
            "end_at": (now - timedelta(days=1)).isoformat(),
            "include_sources": ["platform"],
            "limit": 100,
        },
        headers=auth_headers_system,
    )
    assert invalid_list_response.status_code == 400

    repeated_midnight = await frontend_client.post(
        "/frontend/api/calendar/events",
        json={
            "title": "Holiday",
            "all_day": True,
            "timezone": "America/Havana",
            "start_at": "2024-11-03T05:00:00Z",
            "end_at": "2024-11-04T05:00:00Z",
        },
        headers=auth_headers_system,
    )
    assert repeated_midnight.status_code == 422, repeated_midnight.text
    assert "day boundaries" in repeated_midnight.text

    stale_zone = await frontend_client.post(
        "/frontend/api/calendar/events",
        json={
            "title": "Meeting",
            "timezone": "Europe/Berlin",
            "start_at": "2026-10-25T00:30:00Z",
            "end_at": "2026-10-25T01:30:00Z",
            "zone_offsets_seconds": [7200, 7200],
        },
        headers=auth_headers_system,
    )
    assert stale_zone.status_code == 409, stale_zone.text
    assert stale_zone.json()["error_code"] == "calendar_timezone_conflict"
    assert stale_zone.json()["error_params"] == {"zone": "Europe/Berlin"}

    for invalid in ("2026-10-25T02:30:00", "2026-10-25T02:30:00+02:00", "2026-10-25T02:30:00-00:00"):
        response = await frontend_client.post(
            "/frontend/api/calendar/events/list",
            json={"start_at": invalid, "end_at": "2026-10-25T04:30:00Z"},
            headers=auth_headers_system,
        )
        assert response.status_code == 422, response.text
        assert any(error["loc"] == ["body", "start_at"] for error in response.json()["detail"])


@pytest.mark.asyncio
async def test_calendar_google_oauth_start_redirects_to_provider(
    frontend_client,
    auth_headers_system,
    monkeypatch,
) -> None:
    async def fake_start_google_oauth(
        self,
        user_id: str,
        company_id: str,
        redirect_uri: str,
        return_path: str,
    ) -> str:
        _ = (self, user_id, company_id, redirect_uri, return_path)
        return "https://accounts.google.com/o/oauth2/v2/auth?state=test-state"

    monkeypatch.setattr(CalendarService, "start_google_oauth", fake_start_google_oauth)

    response = await frontend_client.get(
        "/frontend/api/calendar/integrations/google/start",
        params={"return_path": "/networkle/calendar"},
        headers=auth_headers_system,
        follow_redirects=False,
    )

    assert response.status_code in {302, 307}
    location = response.headers.get("location")
    assert location == "https://accounts.google.com/o/oauth2/v2/auth?state=test-state"


@pytest.mark.asyncio
async def test_calendar_google_oauth_callback_redirects_to_return_path(
    frontend_client,
    auth_headers_system,
    monkeypatch,
) -> None:
    async def fake_complete_google_oauth(
        self,
        state: str,
        code: str,
    ) -> str:
        _ = (self, state, code)
        return "/networkle/calendar?view=month"

    monkeypatch.setattr(CalendarService, "complete_google_oauth", fake_complete_google_oauth)

    response = await frontend_client.get(
        "/frontend/api/calendar/integrations/google/callback",
        params={"state": "state-1", "code": "code-1"},
        headers=auth_headers_system,
        follow_redirects=False,
    )

    assert response.status_code in {302, 307}
    location = response.headers.get("location")
    assert location is not None
    assert "calendar_provider=google" in location
    assert "calendar_status=connected" in location
    assert location.startswith("/networkle/calendar?view=month")


@pytest.mark.asyncio
async def test_auth_google_callback_can_finalize_calendar_integration_state(
    frontend_client,
    monkeypatch,
) -> None:
    async def fake_complete_google_oauth(self, state: str, code: str) -> str:
        _ = (self, state, code)
        return "/networkle/calendar"

    monkeypatch.setattr(CalendarService, "complete_google_oauth", fake_complete_google_oauth)

    response = await frontend_client.get(
        "/auth/callback/google",
        params={"state": "calendar-state", "code": "calendar-code"},
        follow_redirects=False,
    )

    assert response.status_code in {302, 307}
    location = response.headers.get("location")
    assert location is not None
    assert location.startswith("/networkle/calendar")
    assert "integration_provider=google" in location
    assert "integration_service=calendar" in location
    assert "integration_status=connected" in location


@pytest.mark.asyncio
async def test_calendar_yandex_connect_requires_username(
    unique_id: str,
    frontend_client,
    auth_headers_system,
) -> None:
    _ = unique_id
    response = await frontend_client.post(
        "/frontend/api/calendar/integrations/connect",
        json={
            "provider": "yandex",
            "access_token": "app-password",
            "refresh_token": None,
            "expires_at": None,
            "scope": None,
            "token_type": None,
            "default_calendar_id": "default",
            "sync_enabled": True,
            "sync_inbound_enabled": True,
            "sync_outbound_enabled": True,
        },
        headers=auth_headers_system,
    )

    assert response.status_code == 400


@pytest.mark.asyncio
async def test_calendar_mailru_connect_uses_preset_base_url(
    unique_id: str,
    frontend_client,
    auth_headers_system,
) -> None:
    response = await frontend_client.post(
        "/frontend/api/calendar/integrations/connect",
        json={
            "provider": "mailru",
            "username": f"user-{unique_id}@mail.ru",
            "access_token": "app-password",
            "default_calendar_id": "default",
            "sync_enabled": True,
            "sync_inbound_enabled": True,
            "sync_outbound_enabled": True,
            "notifications_enabled": True,
        },
        headers=auth_headers_system,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "mailru"
    assert data["settings"]["caldav_base_url"] == "https://calendar.mail.ru"
    assert data["settings"]["default_calendar_id"] == "default"


@pytest.mark.asyncio
async def test_calendar_custom_caldav_requires_base_url(
    unique_id: str,
    frontend_client,
    auth_headers_system,
) -> None:
    response = await frontend_client.post(
        "/frontend/api/calendar/integrations/connect",
        json={
            "provider": "caldav",
            "username": f"user-{unique_id}@example.com",
            "access_token": "app-password",
            "default_calendar_id": "default",
            "sync_enabled": True,
        },
        headers=auth_headers_system,
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_calendar_custom_caldav_connect_with_base_url(
    unique_id: str,
    frontend_client,
    auth_headers_system,
) -> None:
    response = await frontend_client.post(
        "/frontend/api/calendar/integrations/connect",
        json={
            "provider": "caldav",
            "username": f"user-{unique_id}@example.com",
            "access_token": "app-password",
            "caldav_base_url": "https://dav.example.com/",
            "default_calendar_id": "default",
            "sync_enabled": True,
        },
        headers=auth_headers_system,
    )
    assert response.status_code == 200
    data = response.json()
    assert data["provider"] == "caldav"
    assert data["settings"]["caldav_base_url"] == "https://dav.example.com"


@pytest.mark.asyncio
async def test_calendar_integration_notifications_flag_roundtrip(
    unique_id: str,
    frontend_client,
    auth_headers_system,
) -> None:
    connect_response = await frontend_client.post(
        "/frontend/api/calendar/integrations/connect",
        json={
            "provider": "yandex",
            "username": f"user-{unique_id}@yandex.ru",
            "access_token": "app-password",
            "refresh_token": None,
            "expires_at": None,
            "scope": None,
            "token_type": None,
            "default_calendar_id": "default",
            "sync_enabled": True,
            "sync_inbound_enabled": True,
            "sync_outbound_enabled": True,
            "notifications_enabled": False,
        },
        headers=auth_headers_system,
    )
    assert connect_response.status_code == 200
    connect_data = connect_response.json()
    assert connect_data["provider"] == "yandex"
    assert connect_data["settings"]["notifications_enabled"] is False

    reconnect_response = await frontend_client.post(
        "/frontend/api/calendar/integrations/connect",
        json={
            "provider": "yandex",
            "username": f"user-{unique_id}@yandex.ru",
            "access_token": "app-password-2",
            "refresh_token": None,
            "expires_at": None,
            "scope": None,
            "token_type": None,
            "default_calendar_id": "default",
            "sync_enabled": True,
            "sync_inbound_enabled": True,
            "sync_outbound_enabled": True,
            "notifications_enabled": True,
        },
        headers=auth_headers_system,
    )
    assert reconnect_response.status_code == 200
    reconnect_data = reconnect_response.json()
    assert reconnect_data["settings"]["notifications_enabled"] is True


@pytest.mark.asyncio
async def test_calendar_create_event_sends_invite_notification_by_attendee_id(
    unique_id: str,
    frontend_client,
    auth_headers_system,
    auth_token_system_user2,
    system_user2_id: str,
    monkeypatch,
) -> None:
    _ = auth_token_system_user2
    sent_notifications: list[tuple[str, object]] = []

    async def fake_notify_user(user_id: str, notification) -> None:
        sent_notifications.append((user_id, notification))

    monkeypatch.setattr("core.calendar.service.notify_user", fake_notify_user)

    start_at = datetime.now(timezone.utc) + timedelta(hours=1)
    end_at = start_at + timedelta(minutes=30)
    create_payload = {
        "title": f"Invite by attendee_id {unique_id}",
        "kind": "event",
        "source": "platform",
        "mailbox_binding_id": f"mailbind_cal_{unique_id}",
        "source_id": None,
        "namespace": "tests",
        "description": "Invite notification test",
        "location": "Room A",
        "status": "confirmed",
        "timezone": "UTC",
        "all_day": False,
        "start_at": start_at.isoformat(),
        "end_at": end_at.isoformat(),
        "attendees": [{"attendee_id": system_user2_id}],
        "recurrence_rule": None,
        "recurrence_id": None,
        "series_id": None,
        "deep_link": None,
        "metadata": {},
    }
    create_response = await frontend_client.post(
        "/frontend/api/calendar/events",
        json=create_payload,
        headers=auth_headers_system,
    )
    assert create_response.status_code == 200
    created_event = create_response.json()
    event_id = created_event["event_id"]
    try:
        assert len(sent_notifications) == 1
        notified_user_id, notification = sent_notifications[0]
        assert notified_user_id == system_user2_id
        assert notification.type.value == "calendar_new_event"
        assert notification.service == "calendar"
        assert notification.data["event_id"] == event_id
    finally:
        await frontend_client.delete(
            f"/frontend/api/calendar/events/{event_id}",
            headers=auth_headers_system,
        )


@pytest.mark.asyncio
async def test_calendar_create_event_sends_invite_notification_by_attendee_email(
    unique_id: str,
    frontend_client,
    auth_headers_system,
    auth_token_system_user2,
    system_user2_id: str,
    monkeypatch,
) -> None:
    _ = auth_token_system_user2
    sent_notifications: list[tuple[str, object]] = []

    async def fake_notify_user(user_id: str, notification) -> None:
        sent_notifications.append((user_id, notification))

    monkeypatch.setattr("core.calendar.service.notify_user", fake_notify_user)

    attendee_email = f"{system_user2_id}@system.com"
    start_at = datetime.now(timezone.utc) + timedelta(hours=2)
    end_at = start_at + timedelta(minutes=45)
    create_payload = {
        "title": f"Invite by attendee_email {unique_id}",
        "kind": "event",
        "source": "platform",
        "mailbox_binding_id": f"mailbind_cal_{unique_id}",
        "source_id": None,
        "namespace": "tests",
        "description": "Invite notification by email",
        "location": "Room B",
        "status": "confirmed",
        "timezone": "UTC",
        "all_day": False,
        "start_at": start_at.isoformat(),
        "end_at": end_at.isoformat(),
        "attendees": [{"email": attendee_email}],
        "recurrence_rule": None,
        "recurrence_id": None,
        "series_id": None,
        "deep_link": None,
        "metadata": {},
    }
    create_response = await frontend_client.post(
        "/frontend/api/calendar/events",
        json=create_payload,
        headers=auth_headers_system,
    )
    assert create_response.status_code == 200
    created_event = create_response.json()
    event_id = created_event["event_id"]
    try:
        assert len(sent_notifications) == 1
        notified_user_id, notification = sent_notifications[0]
        assert notified_user_id == system_user2_id
        assert notification.type.value == "calendar_new_event"
        assert notification.service == "calendar"
        assert notification.data["event_id"] == event_id
    finally:
        await frontend_client.delete(
            f"/frontend/api/calendar/events/{event_id}",
            headers=auth_headers_system,
        )


@pytest.mark.asyncio
async def test_calendar_integrations_are_isolated_per_mailbox(
    unique_id: str,
    frontend_client,
    auth_headers_system,
) -> None:
    """Два ящика одного провайдера у одного пользователя = две независимые интеграции."""
    first_binding_id = f"mailbind_cal_a_{unique_id}"
    second_binding_id = f"mailbind_cal_b_{unique_id}"

    async def connect(mailbox_binding_id: str, calendar_id: str) -> dict[str, object]:
        response = await frontend_client.post(
            "/frontend/api/calendar/integrations/connect",
            json={
                "provider": "mailru",
                "mailbox_binding_id": mailbox_binding_id,
                "username": f"{mailbox_binding_id}@mail.ru",
                "access_token": "app-password",
                "default_calendar_id": calendar_id,
                "sync_enabled": True,
            },
            headers=auth_headers_system,
        )
        assert response.status_code == 200
        return response.json()

    first = await connect(first_binding_id, f"cal-a-{unique_id}")
    second = await connect(second_binding_id, f"cal-b-{unique_id}")

    assert first["mailbox_binding_id"] == first_binding_id
    assert second["mailbox_binding_id"] == second_binding_id
    assert first["integration_id"] != second["integration_id"]

    try:
        list_response = await frontend_client.get(
            "/frontend/api/calendar/integrations",
            headers=auth_headers_system,
        )
        assert list_response.status_code == 200
        items = list_response.json()["items"]
        by_id = {item["integration_id"]: item for item in items}
        assert by_id[first["integration_id"]]["settings"]["default_calendar_id"] == f"cal-a-{unique_id}"
        assert by_id[second["integration_id"]]["settings"]["default_calendar_id"] == f"cal-b-{unique_id}"

        disconnect_response = await frontend_client.delete(
            f"/frontend/api/calendar/integrations/{first['integration_id']}",
            headers=auth_headers_system,
        )
        assert disconnect_response.status_code == 200

        after_response = await frontend_client.get(
            "/frontend/api/calendar/integrations",
            headers=auth_headers_system,
        )
        remaining_ids = {item["integration_id"] for item in after_response.json()["items"]}
        assert first["integration_id"] not in remaining_ids
        assert second["integration_id"] in remaining_ids
    finally:
        await frontend_client.delete(
            f"/frontend/api/calendar/integrations/{second['integration_id']}",
            headers=auth_headers_system,
        )


@pytest.mark.asyncio
async def test_calendar_sync_requires_known_integration_id(
    unique_id: str,
    frontend_client,
    auth_headers_system,
) -> None:
    start_at = datetime.now(timezone.utc)
    response = await frontend_client.post(
        "/frontend/api/calendar/sync",
        json={
            "integration_id": f"missing-{unique_id}",
            "start_at": start_at.isoformat(),
            "end_at": (start_at + timedelta(days=1)).isoformat(),
        },
        headers=auth_headers_system,
    )
    assert response.status_code == 404
