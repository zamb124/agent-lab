"""Строка лога bus: PlatformEvent и состояние обработки. Таблица ``platform_event_log``."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index, Q, execute_raw
from oxyde.queries.select import Query

from core.events.contract import EventDelivery, PlatformEvent, PlatformEventMeta
from core.models.platform_model import PlatformModel, instant_field
from core.realtime.models import BusProcessingState
from core.types import JsonObject, JsonValue, require_json_object
from core.utils.time import utcnow


class PlatformEventLog(PlatformModel):
    """Durable-лог шины. Алиас ``realtime``, модель глобальная: событие читается по ``event_id``."""

    __database_alias__: ClassVar[str | None] = "realtime"
    __global_model__: ClassVar[bool] = True

    event_id: str = DbField(db_pk=True, max_length=64)
    type: str = DbField(db_type="TEXT")
    company_id: str = DbField(max_length=100)
    meta: JsonObject = DbField(db_type="JSONB")
    processing_state: str = DbField(max_length=32)
    # Независим от выполнения команды. 0 — Redis, n > 0 — канал n, NULL — завершено.
    publication_cursor: int | None = DbField(default=None)
    created_at: datetime = instant_field()
    updated_at: datetime = instant_field()
    payload: JsonValue = DbField(default=None, db_type="JSONB")
    delivery: JsonObject | None = DbField(default=None, db_type="JSONB")
    owner_service: str | None = DbField(default=None, max_length=64)
    causation_id: str | None = DbField(default=None, max_length=64)
    terminal_of_event_id: str | None = DbField(default=None, max_length=64)
    deadline_at: datetime | None = instant_field(default=None)

    @classmethod
    async def create(cls, row: Self) -> Self:
        """Вставляет строку лога."""
        return await cls.objects.create(instance=row)

    @classmethod
    async def timer_recipients_by_revision_desc(
        cls, *, event_id: str, company_id: str, service: str, timer_id: str,
    ) -> set[str]:
        """Последняя версия по адресу. При равенстве отмена побеждает перенос."""
        rows = await execute_raw(
            """
            SELECT recipient FROM (
                SELECT DISTINCT ON (recipient) recipient, event_id
                FROM platform_event_log
                CROSS JOIN LATERAL jsonb_array_elements_text(delivery->'user_ids') AS members(recipient)
                WHERE type LIKE 'notify/%' AND company_id = $1
                  AND jsonb_typeof(delivery->'user_ids') = 'array'
                  AND payload->>'service' = $2
                  AND payload#>>'{presentation,timer_id}' = $3
                  AND payload#>>'{presentation,timer_revision}' IS NOT NULL
                ORDER BY recipient, (payload#>>'{presentation,timer_revision}')::timestamptz DESC,
                         (payload#>>'{presentation,end_timer}')::boolean DESC NULLS LAST,
                         created_at, event_id
            ) AS latest WHERE event_id = $4
            """,
            [company_id, service, timer_id, event_id], using="realtime",
        )
        recipients: set[str] = set()
        for row in rows:
            recipient = require_json_object(row, "timer recipient")["recipient"]
            if not isinstance(recipient, str) or not recipient:
                raise ValueError("Invalid timer recipient")
            recipients.add(recipient)
        return recipients

    @classmethod
    async def list_pending_by_updated_at_asc(cls, *, before: datetime, limit: int) -> list[Self]:
        return await (
            cls.objects.filter(publication_cursor__isnull=False, updated_at__lt=before)
            .order_by("updated_at", "event_id").limit(limit).all()
        )

    @classmethod
    async def advance_publication(cls, event_id: str, cursor: int, next_cursor: int | None) -> bool:
        """Другой процесс, опередивший нас, остаётся владельцем следующего шага."""
        changed = await cls.objects.filter(event_id=event_id, publication_cursor=cursor).update(
            publication_cursor=next_cursor, updated_at=utcnow(),
        )
        return changed == 1

    @classmethod
    async def list_expired_by_deadline_at_asc(cls, *, now: datetime, limit: int) -> list[Self]:
        """Команды с deadline_at < now в received и dispatched, ORDER BY deadline_at ASC, не больше limit."""
        return await (
            cls.objects.filter(
                deadline_at__isnull=False,
                deadline_at__lt=now,
                processing_state__in=[
                    BusProcessingState.RECEIVED.value,
                    BusProcessingState.DISPATCHED.value,
                ],
            )
            .order_by("deadline_at")
            .limit(limit)
            .all()
        )

    @classmethod
    async def list_stranded_received_by_created_at_asc(cls, *, created_before: datetime, limit: int) -> list[Self]:
        """Команды в received старше created_before — fast path dispatch не случился (крэш), ORDER BY created_at ASC."""
        if limit < 1:
            raise ValueError("limit must be >= 1")
        return await (
            cls.objects.filter(
                processing_state=BusProcessingState.RECEIVED.value,
                owner_service__isnull=False,
                publication_cursor__isnull=True,
                deadline_at__gt=utcnow(),
                created_at__lt=created_before,
            )
            .order_by("created_at")
            .limit(limit)
            .all()
        )

    @classmethod
    async def claim_received_for_dispatch(cls, event_id: str) -> bool:
        """Атомарный переход received → dispatched: True только у единственного победителя (rowcount=1)."""
        affected = await cls.objects.filter(
            event_id=event_id,
            deadline_at__gt=utcnow(),
            processing_state=BusProcessingState.RECEIVED.value,
        ).update(
            processing_state=BusProcessingState.DISPATCHED.value,
            updated_at=utcnow(),
        )
        return affected == 1

    @classmethod
    async def set_processing_state(cls, event_id: str, processing_state: BusProcessingState) -> None:
        """Проставить processing_state строки; отсутствие строки — ошибка вызывающего кода."""
        affected = await cls.objects.filter(event_id=event_id).update(
            processing_state=processing_state.value,
            updated_at=utcnow(),
        )
        if affected == 0:
            raise ValueError(f"platform_event_log row {event_id} not found")

    @classmethod
    async def mark_command_terminal_reached(cls, causation_id: str) -> None:
        """Терминал causation_id дошёл до bus: команда покидает received/dispatched в published."""
        _ = await cls.objects.filter(
            event_id=causation_id,
            processing_state__in=[
                BusProcessingState.RECEIVED.value,
                BusProcessingState.DISPATCHED.value,
            ],
        ).update(
            processing_state=BusProcessingState.PUBLISHED.value,
            updated_at=utcnow(),
        )

    @classmethod
    async def first_terminal_by_created_at_asc(cls, causation_id: str) -> Self | None:
        """Верифицированный первый терминал команды causation_id, ORDER BY created_at ASC."""
        return await (
            cls.objects.filter(terminal_of_event_id=causation_id)
            .order_by("created_at")
            .first()
        )

    @classmethod
    def _terminal_rows(cls, causation_id: str) -> Query[Self]:
        return cls.objects.filter(causation_id=causation_id).filter(
            Q(type__endswith="_succeeded") | Q(type__endswith="_failed")
        )

    @classmethod
    async def has_terminal(cls, causation_id: str) -> bool:
        """У causation_id есть исход _succeeded или _failed."""
        return await cls._terminal_rows(causation_id).first() is not None

    @classmethod
    async def latest_terminal_by_created_at_desc(cls, causation_id: str) -> Self | None:
        """Последний исход causation_id, ORDER BY created_at DESC."""
        return await cls._terminal_rows(causation_id).order_by("-created_at").first()

    class Meta:
        is_table: bool = True
        table_name: str = "platform_event_log"
        indexes: list[Index] = [
            Index(["type"]),
            Index(["causation_id"]),
            Index(["deadline_at", "processing_state"]),
            Index(["company_id", "created_at"]),
            Index(
                ["updated_at", "event_id"], name="platform_event_log_pending_publication_idx",
                where="publication_cursor IS NOT NULL",
            ),
        ]

    def platform_event(self) -> PlatformEvent:
        delivery: EventDelivery | None = None
        if self.delivery is not None:
            delivery = EventDelivery.model_validate(self.delivery)
        return PlatformEvent(
            event_id=self.event_id,
            type=self.type,
            company_id=self.company_id,
            payload=self.payload,
            meta=PlatformEventMeta.model_validate(self.meta),
            delivery=delivery,
        )
