"""Встречи, видимость которых подтверждена членством в канале Sync."""

from datetime import timedelta
from typing import Literal, Self

from pydantic import Field, model_validator

from core.calendar.service import CalendarService
from core.capabilities.domain import CapabilityDomain
from core.models.base import StrictBaseModel
from core.models.calendar_models import CalendarEventStatus
from core.request_scope import require_company
from core.types import JsonObject, require_json_object
from core.utils.time import Instant


class MeetingWindow(StrictBaseModel):
    start_at: Instant = Field(description="Inclusive ISO 8601 start with timezone.")
    end_at: Instant = Field(description="Exclusive ISO 8601 end with timezone.")
    offset: int = Field(
        default=0, ge=0, description="Use next_offset from the previous page of the same range."
    )
    limit: int = Field(default=50, ge=1, le=200, description="Maximum visible meetings to return.")

    @model_validator(mode="after")
    def check_window(self) -> Self:
        if not timedelta(0) < self.end_at - self.start_at <= timedelta(days=31):
            raise ValueError("Choose a positive interval of up to 31 days")
        return self


class MeetingSlot(StrictBaseModel):
    start_at: Instant
    end_at: Instant
    status: CalendarEventStatus
    all_day: bool


class MeetingSchedule(StrictBaseModel):
    source: Literal["sync"] = "sync"
    complete_calendar: Literal[False] = False
    items: list[MeetingSlot]
    limit_reached: bool
    next_offset: int | None


async def _schedule(service: CalendarService, window: MeetingWindow) -> JsonObject:
    scope = require_company()
    events, next_offset = await service.visible_meetings(
        company_id=scope.company_id,
        start_at=window.start_at,
        end_at=window.end_at,
        limit=window.limit,
        offset=window.offset,
    )
    schedule = MeetingSchedule(
        items=[MeetingSlot.model_validate(event, from_attributes=True) for event in events],
        limit_reached=next_offset is not None,
        next_offset=next_offset,
    )
    return require_json_object(schedule.model_dump(mode="json"), "calendar.list")


CALENDAR = CapabilityDomain[CalendarService]("calendar", tags=["scheduling"])
CALENDAR.declare(
    "list",
    "Calendar · Sync meetings",
    "Календарь встреч Sync за период. Lists times of visible scheduled Sync meetings only. Other calendars and personal events are excluded. Never infer availability from missing entries.",
    MeetingWindow,
    _schedule,
    response=MeetingSchedule,
    effects=("read",),
    connected=True,
    public_schema=True,
)
