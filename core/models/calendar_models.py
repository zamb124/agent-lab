"""
Модели календаря платформы.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import ClassVar, Self, override

from oxyde import Field as DbField
from oxyde import Index, execute_raw
from oxyde.queries.select import Query
from pydantic import ConfigDict, Field, field_validator, model_validator

from core.models.base import StrictBaseModel
from core.models.platform_model import PlatformModel, instant_field
from core.types import require_json_object
from core.utils.time import (
    Instant,
    TimeZoneName,
    day_start,
    time_zone,
    utcnow,
)


class CalendarProvider(StrEnum):
    PLATFORM = "platform"
    GOOGLE = "google"
    YANDEX = "yandex"
    MAILRU = "mailru"
    CALDAV = "caldav"


class CalendarEventSource(StrEnum):
    PLATFORM = "platform"
    NETWORKLE = "networkle"
    SYNC = "sync"
    FLOWS = "flows"
    GOOGLE = "google"
    YANDEX = "yandex"
    MAILRU = "mailru"
    CALDAV = "caldav"


class CalendarEventStatus(StrEnum):
    CONFIRMED = "confirmed"
    TENTATIVE = "tentative"
    CANCELLED = "cancelled"


class CalendarAttendee(StrictBaseModel):
    attendee_id: str | None = None
    email: str | None = None
    display_name: str | None = None
    response_status: str = Field(default="needsAction")


class CalendarExternalRef(StrictBaseModel):
    provider: CalendarProvider
    calendar_id: str
    external_event_id: str
    etag: str | None = None
    last_synced_at: Instant | None = None


def _calendar_required(value: str, field_name: str) -> str:
    if value == "":
        raise ValueError(f"{field_name} cannot be empty.")
    return value

class CalendarEvent(PlatformModel):
    """Событие календаря. Таблица ``calendar_events`` в ``platform_shared``.

    ``__global_model__``: напоминание о Sync-встрече читает все компании.
    """

    __database_alias__: ClassVar[str | None] = "shared"
    __global_model__: ClassVar[bool] = True
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    event_id: str = DbField(db_pk=True, max_length=255)

    class Meta:
        is_table: bool = True
        table_name: str = "calendar_events"
        indexes: list[Index] = [
            Index(("company_id", "source", "source_id"), unique=True),
            Index(("company_id", "start_at", "end_at")),
            Index(("company_id", "kind", "start_at")),
            Index(("attendees",), method="gin"),
            Index(("external_refs",), method="gin"),
            Index(("metadata",), method="gin"),
        ]

    source: CalendarEventSource = DbField(db_index=True, max_length=64)
    source_id: str = DbField(max_length=255)
    company_id: str = DbField(db_index=True, max_length=255)
    namespace: str | None = DbField(default=None, db_index=True, max_length=255)
    kind: str = DbField(db_index=True, max_length=64)
    title: str = DbField(max_length=1024)
    description: str | None = DbField(default=None, db_type="TEXT")
    location: str | None = DbField(default=None, max_length=1024)
    status: CalendarEventStatus = DbField(default=CalendarEventStatus.CONFIRMED, db_index=True, max_length=32)
    timezone: str = DbField(max_length=64)
    all_day: bool = DbField(default=False)
    start_at: datetime = instant_field(db_index=True)
    end_at: datetime = instant_field(db_index=True)
    sync_join_reminder_sent_at: datetime | None = instant_field(default=None)
    attendees: list[CalendarAttendee] = DbField(default_factory=list, db_type="JSONB")
    recurrence_rule: str | None = DbField(default=None, db_type="TEXT")
    recurrence_id: str | None = DbField(default=None, db_index=True, max_length=255)
    series_id: str | None = DbField(default=None, db_index=True, max_length=255)
    deep_link: str | None = DbField(default=None, db_type="TEXT")
    external_refs: list[CalendarExternalRef] = DbField(default_factory=list, db_type="JSONB")
    metadata: dict[str, str] = DbField(default_factory=dict, db_type="JSONB")
    mailbox_binding_id: str | None = DbField(default=None, db_index=True, max_length=255)
    created_by_user_id: str | None = DbField(default=None, db_index=True, max_length=255)
    updated_by_user_id: str | None = DbField(default=None, db_index=True, max_length=255)
    created_at: datetime = instant_field(default_factory=utcnow)
    updated_at: datetime = instant_field(default_factory=utcnow)

    @override
    async def pre_save(self, *, is_create: bool, update_fields: set[str] | None = None) -> None:
        _ = is_create, update_fields
        if self.event_id == "" or self.company_id == "" or self.source_id == "" or self.title == "":
            raise ValueError("event_id, company_id, source_id and title are required")
        _ = time_zone(self.timezone)
        self.updated_at = utcnow()

    @classmethod
    async def by_event_id(cls, company_id: str, event_id: str) -> Self | None:
        """Строка компании по event_id. Нет строки — None. Пустые company_id и event_id — ValueError."""
        return await cls.objects.filter(
            event_id=_calendar_required(event_id, "event_id"),
            company_id=_calendar_required(company_id, "company_id"),
        ).get_or_none()

    @classmethod
    async def by_company_source_and_source_id(
        cls, company_id: str, source: str, source_id: str
    ) -> Self | None:
        """Уникальный ключ company_id, source, source_id. Нет строки — None."""
        return await cls.objects.filter(
            company_id=_calendar_required(company_id, "company_id"),
            source=CalendarEventSource(source),
            source_id=_calendar_required(source_id, "source_id"),
        ).get_or_none()

    @classmethod
    async def merge_by_event_id(cls, event: Self) -> None:
        """Слияние по event_id. Возвращает None. Тот же source и source_id с другим event_id — ValueError. event_id другой компании — ValueError."""
        event_id = _calendar_required(event.event_id, "event_id")
        clash = await cls.by_company_source_and_source_id(event.company_id, event.source, event.source_id)
        if clash is not None and clash.event_id != event_id:
            raise ValueError("calendar event already exists for this company, source and source_id")
        existing = await cls.objects.filter(event_id=event_id).get_or_none()
        if existing is None:
            _ = await cls.objects.create(instance=event)
            return
        if existing.company_id != event.company_id:
            raise ValueError("event_id belongs to another company")
        _ = await event.save()

    @classmethod
    async def delete_by_company_and_event(cls, company_id: str, event_id: str) -> bool:
        """Удаление события компании. Нет строки — False."""
        deleted = await cls.objects.filter(
            event_id=_calendar_required(event_id, "event_id"),
            company_id=_calendar_required(company_id, "company_id"),
        ).delete()
        return deleted > 0

    @classmethod
    async def list_overlapping_by_start_at_asc(
        cls,
        company_id: str,
        start_at: datetime,
        end_at: datetime,
        limit: int,
        *,
        meeting_ids: set[str] | None = None,
    ) -> list[Self]:
        """События, пересекающие окно, ORDER BY start_at ASC, не больше limit. Пустой company_id — ValueError company_id cannot be empty. limit в теле не проверяется."""
        query = cls.objects.filter(
            company_id=_calendar_required(company_id, "company_id"),
            start_at__lt=end_at,
            end_at__gt=start_at,
        )
        if meeting_ids is not None:
            if not meeting_ids:
                return []
            query = query.filter(
                source=CalendarEventSource.PLATFORM, kind="meeting", event_id__in=list(meeting_ids)
            )
        return await query.order_by("start_at").limit(limit).all()

    def _unsent_revision(self) -> Query[CalendarEvent]:
        return CalendarEvent.objects.filter(
            company_id=self.company_id, event_id=self.event_id, updated_at=self.updated_at,
            sync_join_reminder_sent_at__isnull=True,
        )

    async def reminder_pending(self) -> bool:
        """За время получения ссылки встреча могла измениться или исчезнуть."""
        return self.sync_join_reminder_sent_at is None and await self._unsent_revision().exists()

    async def mark_reminder_sent_if_unchanged(self) -> bool:
        """Обновляем только отметку и версию, не перезаписывая метаданные встречи."""
        now = utcnow()
        changed = await self._unsent_revision().update(sync_join_reminder_sent_at=now, updated_at=now)
        return changed == 1

    @classmethod
    async def list_unsent_platform_meeting_reminders_by_start_at_asc(
        cls,
        *,
        window_start: datetime,
        window_end: datetime,
        limit: int,
    ) -> list[Self]:
        """События платформы в полуинтервале start_at, с sync_link_token, sync_meeting = 1 и без sync_join_reminder_sent_at. ORDER BY start_at ASC, не больше limit. limit в теле не проверяется."""
        rows = await execute_raw(
            """
            SELECT event_id, company_id, source::text AS source, source_id, namespace, kind, title,
                   description, location, status::text AS status, timezone, all_day, start_at, end_at,
                   attendees, recurrence_rule, recurrence_id, series_id, deep_link,
                   external_refs, metadata, mailbox_binding_id, created_by_user_id,
                   updated_by_user_id, created_at, updated_at, sync_join_reminder_sent_at
            FROM calendar_events
            WHERE source::text = $1
              AND start_at >= $2
              AND start_at < $3
              AND status::text <> $5
              AND metadata->>'sync_link_token' <> ''
              AND metadata->>'sync_meeting' = '1'
              AND sync_join_reminder_sent_at IS NULL
            ORDER BY start_at ASC
            LIMIT $4
            """,
            [CalendarEventSource.PLATFORM.value, window_start, window_end, limit, CalendarEventStatus.CANCELLED.value],
            using="shared",
        )
        return [
            cls.model_validate(require_json_object(row, "calendar_events"))
            for row in rows
        ]


class CalendarEventUpsertPayload(StrictBaseModel):
    title: str
    kind: str = "event"
    source: CalendarEventSource = CalendarEventSource.PLATFORM
    source_id: str | None = None
    namespace: str | None = None
    description: str | None = None
    location: str | None = None
    status: CalendarEventStatus = CalendarEventStatus.CONFIRMED
    timezone: TimeZoneName
    all_day: bool = False
    start_at: Instant
    end_at: Instant
    attendees: list[CalendarAttendee] = Field(default_factory=list)
    recurrence_rule: str | None = None
    recurrence_id: str | None = None
    series_id: str | None = None
    deep_link: str | None = None
    metadata: dict[str, str] = Field(default_factory=dict)
    mailbox_binding_id: str | None = None

    def _local_boundaries(self) -> tuple[datetime, datetime]:
        zone = time_zone(self.timezone)
        try:
            return self.start_at.astimezone(zone), self.end_at.astimezone(zone)
        except OverflowError as exc:
            raise ValueError("Calendar date outside supported range") from exc

    @model_validator(mode="after")
    def _check_all_day_boundaries(self) -> Self:
        if self.all_day:
            for boundary, local in zip((self.start_at, self.end_at), self._local_boundaries(), strict=True):
                if boundary != day_start(local.date(), self.timezone):
                    raise ValueError("All-day events require day boundaries in the event timezone")
        return self

    @field_validator("metadata")
    @classmethod
    def _only_scheduler_marks_delivery(cls, metadata: dict[str, str]) -> dict[str, str]:
        if "sync_join_reminder_sent_at" in metadata:
            raise ValueError("Reminder receipt is managed by the scheduler")
        return metadata


class CalendarIntegrationCredentials(StrictBaseModel):
    username: str | None = None
    access_token: str
    refresh_token: str | None = None
    expires_at: Instant | None = None
    scope: str | None = None
    token_type: str | None = None


class CalendarIntegrationSettings(StrictBaseModel):
    default_calendar_id: str | None = None
    caldav_base_url: str | None = None
    sync_enabled: bool = True
    sync_inbound_enabled: bool = True
    sync_outbound_enabled: bool = True
    notifications_enabled: bool = True


class CalendarIntegrationCredentialMetadata(StrictBaseModel):
    username: str | None = None
    calendar_settings: CalendarIntegrationSettings = Field(default_factory=CalendarIntegrationSettings)


class CalendarIntegration(StrictBaseModel):
    integration_id: str
    company_id: str
    user_id: str
    provider: CalendarProvider
    mailbox_binding_id: str | None = None
    credentials: CalendarIntegrationCredentials = Field(exclude=True)
    settings: CalendarIntegrationSettings = Field(default_factory=CalendarIntegrationSettings)
    created_at: Instant
    updated_at: Instant


class CalendarAutolinkStatus(StrEnum):
    """
    Итог авто-подъёма календаря для почтового ящика. Хранится на MailboxBinding,
    возвращается календарём в CalendarAutolinkOutcome.
    """

    LINKED = "linked"
    UNSUPPORTED = "unsupported"
    NEEDS_OAUTH = "needs_oauth"
    NEEDS_PASSWORD = "needs_password"
    FAILED = "failed"
    DISABLED = "disabled"


class CalendarAutolinkOutcome(StrictBaseModel):
    status: CalendarAutolinkStatus
    provider: CalendarProvider | None = None
    integration_id: str | None = None
    detail: str


class CalendarIntegrationConnectPayload(StrictBaseModel):
    provider: CalendarProvider
    mailbox_binding_id: str | None = None
    username: str | None = None
    access_token: str
    refresh_token: str | None = None
    expires_at: Instant | None = None
    scope: str | None = None
    token_type: str | None = None
    default_calendar_id: str | None = None
    caldav_base_url: str | None = None
    sync_enabled: bool = True
    sync_inbound_enabled: bool = True
    sync_outbound_enabled: bool = True
    notifications_enabled: bool = True
