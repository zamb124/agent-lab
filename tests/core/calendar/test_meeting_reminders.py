"""Срок, изоляция и отмена напоминания от календаря до нативного push."""

from datetime import UTC, datetime, timedelta

import pytest

from core.calendar.reminders import (
    SYNC_LINK_TOKEN_META,
    SYNC_MEETING_FLAG_META,
    meeting_change,
    meeting_reminder,
)
from core.models.calendar_models import (
    CalendarEvent,
    CalendarEventSource,
    CalendarEventStatus,
)
from core.push.message import PushMessage

pytestmark = [pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch, pytest.mark.real_taskiq]

NOW = datetime(2031, 6, 2, 10, tzinfo=UTC)


def _event(key: str) -> CalendarEvent:
    return CalendarEvent(
        event_id=key, company_id=f"company_{key}", source_id=key, source=CalendarEventSource.PLATFORM,
        kind="meeting", title="План отдела", timezone="UTC", deep_link="/calendar/",
        start_at=NOW + timedelta(minutes=15), end_at=NOW + timedelta(hours=1),
        metadata={SYNC_MEETING_FLAG_META: "1", SYNC_LINK_TOKEN_META: "link"},
        sync_join_reminder_sent_at=NOW,
    )


def test_calendar_changes_keep_only_the_correct_timer() -> None:
    event = _event("one")
    start = meeting_reminder(event, "/calendar/")
    first = PushMessage.from_notification("a", start, company_id=event.company_id, recipient_id="member")
    assert first.timer_thread()
    assert start.presentation and start.presentation.timer_revision == event.updated_at
    assert "start_at" not in start.data
    assert meeting_change(event, event, NOW) is None
    assert meeting_change(event, None, event.start_at) is None
    assert meeting_change(event.model_copy(update={"metadata": {}}), None, NOW) is None

    deadline = NOW + timedelta(minutes=44)
    moved = event.model_copy(update={"updated_at": event.updated_at + timedelta(microseconds=1), "start_at": deadline, "deep_link": "/sync/"})
    change = meeting_change(event, moved, NOW)
    assert change and change.presentation and change.presentation.countdown_until == deadline
    assert change.action_url == "/sync/"
    update = PushMessage.from_notification("b", change, company_id=event.company_id, recipient_id="member")
    assert update.timer_thread() == first.timer_thread()
    assert update.timer_version() == first.timer_version() + 2
    assert update.presentation_fields() == {"countdown": str(int(deadline.timestamp()))}
    assert update.activity_payload(int(NOW.timestamp())) == {
        "aps": {"event": "update", "timestamp": int(change.created_at.timestamp()),
                "stale-date": int(deadline.timestamp()),
                "content-state": {"deadlineUnix": int(deadline.timestamp()), "timerVersion": update.timer_version()}}
    }
    for company, user in ((event.company_id, "other"), ("other", "member")):
        other = PushMessage.from_notification("b", change, company_id=company, recipient_id=user)
        assert other.timer_thread() != first.timer_thread()


def test_calendar_stops_without_exposing_meeting_details() -> None:
    event = _event("ended")
    for final in (
        None,
        event.model_copy(update={"status": CalendarEventStatus.CANCELLED}),
        event.model_copy(update={"start_at": NOW}),
        event.model_copy(update={"start_at": NOW + timedelta(hours=9)}),
        event.model_copy(update={"metadata": {}}),
    ):
        change = meeting_change(event, final, NOW)
        assert change and change.presentation and change.presentation.end_timer
        assert change.action_url is None and change.data == {} and event.title not in change.model_dump_json()
        end = PushMessage.from_notification("end", change, company_id=event.company_id, recipient_id="member")
        assert end.presentation_fields() == {} and end.native_metadata()["timer_end"] == "1"
        assert end.activity_payload(int(NOW.timestamp())) == {
            "aps": {"event": "end", "timestamp": int(change.created_at.timestamp()),
                    "dismissal-date": int(NOW.timestamp()) - 1,
                    "content-state": {"deadlineUnix": int(NOW.timestamp()), "timerVersion": end.timer_version()}}
        }


@pytest.mark.asyncio
async def test_reminder_selection_and_concurrent_change(unique_id: str) -> None:
    active, cancelled, sent = (_event(f"{unique_id}_{i}") for i in range(3))
    cancelled.status = CalendarEventStatus.CANCELLED
    for event in (active, cancelled):
        event.sync_join_reminder_sent_at = None
    for event in (active, cancelled, sent):
        _ = await CalendarEvent.set(event)

    async def pending() -> list[CalendarEvent]:
        records = await CalendarEvent.list_unsent_platform_meeting_reminders_by_start_at_asc(
            window_start=NOW + timedelta(minutes=14), window_end=NOW + timedelta(minutes=16), limit=1000,
        )
        return [row for row in records if row.event_id.startswith(unique_id)]

    original, = await pending()
    assert original.event_id == active.event_id
    active.title = "Новая тема"
    await CalendarEvent.merge_by_event_id(active)
    assert not await original.mark_reminder_sent_if_unchanged()
    changed, = await pending()
    assert changed.title == active.title
    assert await changed.mark_reminder_sent_if_unchanged()
    assert await pending() == []
    assert await CalendarEvent.delete_by_company_and_event(active.company_id, active.event_id)
    assert not await original.mark_reminder_sent_if_unchanged()
    assert await CalendarEvent.by_event_id(active.company_id, active.event_id) is None


def test_cover_is_public_optional_and_never_part_of_cancellation() -> None:
    event = _event("cover")
    for url in ("https://example.com/tracker.png", "https://linnex.io/static/private.png?x=1", ""):
        event.metadata["reminder_image_url"] = url
        reminder = meeting_reminder(event, "/calendar/")
        assert reminder.presentation and reminder.presentation.image_url is None
        assert reminder.presentation.countdown_until == event.start_at
    image = "https://linnex.io/static/core/pwa/icons/icon-192x192.png"
    event.metadata["reminder_image_url"] = image
    moved = meeting_change(event, event.model_copy(update={"start_at": NOW + timedelta(minutes=30)}), NOW)
    assert moved and moved.presentation and moved.presentation.image_url == image
    end = meeting_change(event, None, NOW)
    assert end and end.presentation and end.presentation.image_url is None and end.action_url is None
