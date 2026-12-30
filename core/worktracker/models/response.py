"""Рабочее время очереди и одна фаза ожидания ответа.

Часы смены задаются в локальном времени. Интервалы и лимиты считаются в UTC,
чтобы фактическая длительность смены учитывала пропуск или повтор часа.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from core.utils.time import CalendarDayText, Instant, TimeZoneName, parse_instant, time_zone
from core.worktracker.models.types import WorktrackerModel

ResponseFilter = Literal["waiting", "answered", "customer", "overdue", "closed"]
ClockTime = Annotated[str, Field(pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")]


class ResponsePolicy(WorktrackerModel):
    enabled: bool
    timezone: TimeZoneName
    starts: ClockTime
    ends: ClockTime
    weekdays: list[Annotated[int, Field(ge=0, le=6)]] = Field(min_length=1, max_length=7)
    days_off: list[CalendarDayText] = Field(default_factory=list, max_length=366)
    operator_ids: list[str] = Field(default_factory=list, max_length=500)
    first_minutes: int = Field(ge=1, le=1440)
    next_minutes: int = Field(ge=1, le=1440)

    @model_validator(mode="after")
    def unique_entries(self) -> Self:
        for entries in (self.weekdays, self.days_off, self.operator_ids):
            if len(set(entries)) != len(entries):
                raise ValueError("Duplicate schedule entry")
        if "" in self.operator_ids:
            raise ValueError("An operator ID is required")
        return self

    def _boundary(self, day: date, clock: time) -> datetime:
        zone = time_zone(self.timezone)
        local = datetime.combine(day, clock, tzinfo=zone)
        # Первое вхождение повторившегося времени. При пропуске — первый
        # существующий момент смены, а не произвольное смещение на час.
        while True:
            instant = parse_instant(local)
            if instant.astimezone(zone) == local:
                return instant
            local += timedelta(minutes=1)

    def window(self, since: datetime, *, first: bool) -> tuple[datetime, datetime]:
        """Первый рабочий момент и срок. Равные границы означают сутки."""
        cursor = parse_instant(since)
        if not self.enabled:
            raise ValueError("Cannot calculate a disabled schedule")
        start, end = time.fromisoformat(self.starts), time.fromisoformat(self.ends)
        day = cursor.astimezone(time_zone(self.timezone)).date() - timedelta(days=1)
        remaining = timedelta(minutes=self.first_minutes if first else self.next_minutes)
        opening = None
        holidays = set(self.days_off)
        while True:
            tomorrow = day + timedelta(days=1)
            if day.weekday() in self.weekdays and day.isoformat() not in holidays:
                left = max(cursor, self._boundary(day, start))
                overnight = end <= start
                right = self._boundary(tomorrow if overnight else day, end)
                if overnight and tomorrow.isoformat() in holidays:
                    right = self._boundary(tomorrow, time.min)
                if right > left:
                    if opening is None:
                        opening = left
                    if right - left >= remaining:
                        return opening, left + remaining
                    remaining -= right - left
                    cursor = right
            day = tomorrow


class ReplyDecision(WorktrackerModel):
    """Действие после доставки сообщения. Привязка к последней прочитанной позиции."""
    action: Literal["wait", "resolve"]
    after_message_id: str = Field(min_length=1, max_length=64)


class ReplyIntent(WorktrackerModel):
    """Только адрес квитанции. Содержание переписки хранится в её источнике."""
    message_id: str = Field(min_length=1, max_length=64)
    sender_id: str = Field(min_length=1)
    team: bool
    decision: ReplyDecision | None = None


class QueueResponse(WorktrackerModel):
    """Фаза меняется только от принятого сообщения, независимо от назначения."""

    activity_at: Instant
    waiting_since: Instant | None
    first_answered_at: Instant | None = None
    waiting_for_customer: bool = False
    resolved_by_reply: bool = False
    confirmed_by_requester: bool = False
    notified: bool = False
    escalated: bool = False

    def alarms(self, policy: ResponsePolicy | None) -> tuple[datetime | None, datetime | None]:
        if not self.waiting_since:
            return None, None
        if not policy or not policy.enabled:
            return None, None if self.notified else self.waiting_since
        opening, deadline = policy.window(self.waiting_since, first=self.first_answered_at is None)
        if not self.notified:
            return deadline, opening
        return deadline, None if self.escalated else deadline
