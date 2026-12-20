"""Один контракт напоминания Sync для планировщика и изменений встречи."""

import hashlib
from datetime import datetime, timedelta
from typing import Literal
from uuid import NAMESPACE_URL, uuid5

from core.models.calendar_models import (
    CalendarEvent,
    CalendarEventSource,
    CalendarEventStatus,
)
from core.push.presentation import PushPresentation, public_image
from core.utils.time import format_instant
from core.websocket.publisher import Notification, NotificationType

REMINDER_IMAGE_META = "reminder_image_url"
SYNC_LINK_TOKEN_META = "sync_link_token"
SYNC_CHANNEL_ID_META = "sync_channel_id"
SYNC_MEETING_FLAG_META = "sync_meeting"
SYNC_METADATA = {SYNC_LINK_TOKEN_META, SYNC_CHANNEL_ID_META, SYNC_MEETING_FLAG_META}


def calendar_notification_id(
    event: CalendarEvent, action: Literal["invite", "start", "change", "remove", "cancel"],
) -> str:
    """Стабильная версия факта для повторной отправки, независимо от запуска планировщика."""
    key = f"calendar/{action}/{len(event.company_id)}:{event.company_id}/{event.event_id}/{format_instant(event.updated_at)}"
    return f"e_{uuid5(NAMESPACE_URL, key).hex}"


def _timer_id(event: CalendarEvent) -> str:
    return hashlib.sha256(event.event_id.encode()).hexdigest()


def meeting_reminder(event: CalendarEvent, action_url: str, *, moved: bool = False) -> Notification:
    start = event.start_at
    visual = PushPresentation(
        image_url=public_image(event.metadata.get(REMINDER_IMAGE_META)),
        countdown_until=start,
        timer_id=_timer_id(event),
        timer_revision=event.updated_at,
    )
    return Notification(
        type=NotificationType.CALENDAR_SYNC_MEETING_REMINDER,
        title="Встреча перенесена" if moved else "Скоро встреча Sync",
        message=event.title,
        presentation=visual,
        service="calendar",
        data={"event_id": event.event_id, "company_id": event.company_id},
        action_url=action_url,
    )


def finish_reminder(event: CalendarEvent) -> Notification:
    # Also used for removed participants. Do not include the title, time or join link.
    return Notification(
        type=NotificationType.CALENDAR_SYNC_MEETING_REMINDER,
        title="Таймер остановлен",
        message="Напоминание о встрече больше не актуально.",
        service="calendar",
        presentation=PushPresentation(timer_id=_timer_id(event), timer_revision=event.updated_at, end_timer=True),
    )


def has_reminder(event: CalendarEvent, now: datetime) -> bool:
    return (
        event.source == CalendarEventSource.PLATFORM and event.status != CalendarEventStatus.CANCELLED
        and event.metadata.get(SYNC_MEETING_FLAG_META) == "1" and event.sync_join_reminder_sent_at is not None
        and event.start_at > now
    )


def meeting_change(previous: CalendarEvent, current: CalendarEvent | None, now: datetime) -> Notification | None:
    """Changes to an already announced meeting. A later reminder starts a new window."""
    if not has_reminder(previous, now):
        return None
    if current is None or not has_reminder(current, now) or not current.deep_link:
        return finish_reminder(previous)
    start = current.start_at
    if start == previous.start_at and current.deep_link == previous.deep_link:
        return None
    if start > now + timedelta(hours=8):
        return finish_reminder(previous)
    return meeting_reminder(current, current.deep_link, moved=True)
