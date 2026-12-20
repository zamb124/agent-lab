"""Каталог событий календаря на шине `platform:events`."""

from __future__ import annotations

from pydantic import BaseModel

from core.events import register_platform_event
from core.models.calendar_models import CalendarEvent
from core.types import JsonObject
from core.utils.time import Instant, TimeZoneName, format_instant

CALENDAR_EVENT_CREATED = "calendar/event/created"


class CalendarEventCreatedPayload(BaseModel):
    event_id: str
    company_id: str
    start_at: Instant
    end_at: Instant
    timezone: TimeZoneName
    title: str | None = None
    provider: str | None = None


def calendar_event_details(event: CalendarEvent) -> JsonObject:
    """Одинаковые границы встречи в доменном событии и уведомлении. Без заголовка и ссылок."""
    return {
        "event_id": event.event_id,
        "company_id": event.company_id,
        "start_at": format_instant(event.start_at),
        "end_at": format_instant(event.end_at),
        "timezone": event.timezone,
    }


register_platform_event(
    CALENDAR_EVENT_CREATED,
    CalendarEventCreatedPayload,
    description="Создано / получено приглашение на событие календаря.",
)
