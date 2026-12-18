"""Durable-проекция волны client tools: parked wave → claim lease → close.

Одна строка = одна припаркованная волна ``ClientToolsInterrupt`` (local_* вызовы,
исполняемые клиентом на машине пользователя). Строка пишется в той же транзакции,
что и событие ``RunTerminal``. Redis хранит только присутствие устройств.

Исполнитель получает аренду под блокировкой строки и продлевает её через
``refresh_claim``. Отсчёт дедлайна начинается после истечения аренды.
Незахваченную волну закрывает sweeper дедлайна синтетическим результатом.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index, atomic
from pydantic import field_validator

from core.a2a.client_tools import ClientToolCallSpec, ClientToolResultsMessage
from core.models.platform_model import PlatformModel
from core.types import JsonObject
from core.utils.time import utcnow

# Lease исполнения волны (approval UX): пока жив, другие устройства волну не трогают.
CLAIM_TTL_SECONDS = 600
# Дедлайн незахваченной волны: 120 с без живого claim — sweeper закрывает синтетикой.
WAVE_DEADLINE_SECONDS = 120


class ClientToolWaveStatus(StrEnum):
    """Жизненный цикл волны."""

    pending = "pending"
    closing = "closing"
    closed = "closed"


class ClientToolWaveCloseReason(StrEnum):
    """Причина закрытия волны."""

    results = "results"
    user_takeover = "user_takeover"
    deadline = "deadline"
    fail_fast = "fail_fast"
    canceled = "canceled"
    superseded = "superseded"
    failed = "failed"


class ClientToolWave(PlatformModel):
    """Припаркованная волна client tools. Таблица ``client_tool_waves`` в flows.

    ``__global_model__``: sweeper дедлайна обходит строки всех компаний одним
    проходом; ``company_id`` — scope владельца для резюма и доступа устройств.
    """

    __database_alias__: ClassVar[str | None] = "flows"
    __global_model__: ClassVar[bool] = True

    task_id: str = DbField(db_pk=True, max_length=255)

    class Meta:
        is_table: bool = True
        table_name: str = "client_tool_waves"
        indexes: list[Index] = [
            Index(("status", "deadline_at")),
            Index(("company_id", "user_id", "status", "parked_at")),
        ]

    company_id: str = DbField(max_length=255)
    user_id: str = DbField(max_length=255)
    session_id: str = DbField(max_length=255)
    flow_id: str = DbField(max_length=255)
    branch_id: str = DbField(default="", max_length=255)
    context_id: str = DbField(max_length=255)
    calls: list[JsonObject] = DbField(default_factory=list, db_type="JSONB")
    question: str = DbField(default="", db_type="TEXT")
    device_name: str | None = DbField(default=None, max_length=255)
    status: ClientToolWaveStatus = DbField(
        default=ClientToolWaveStatus.pending, max_length=32
    )
    parked_at: datetime = DbField()
    deadline_at: datetime = DbField()
    claimed_by: str | None = DbField(default=None, max_length=255)
    lease_id: str | None = DbField(default=None, max_length=64)
    claim_until: datetime | None = DbField(default=None)
    close_reason: ClientToolWaveCloseReason | None = DbField(default=None, max_length=32)
    closed_at: datetime | None = DbField(default=None)
    context_data: JsonObject = DbField(default_factory=dict, db_type="JSONB")

    @field_validator("parked_at", "deadline_at", "claim_until", "closed_at")
    @classmethod
    def as_utc(cls, value: datetime | None) -> datetime | None:
        """Oxyde читает PostgreSQL timestamp без зоны. Время волны хранится в UTC."""
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)

    def active_claim_owner(self, now: datetime) -> str | None:
        """Идентификатор устройства с действующей арендой волны."""
        if self.claim_until is None or self.claim_until <= now:
            return None
        return self.claimed_by

    def _renew_delivery(self, now: datetime, lease: datetime | None) -> None:
        """Локальный результат принадлежит устройству, где уже мог произойти эффект."""
        # IDE получает папку от ACP и указывает устройство без ревизии Desktop.
        local = any(
            call.workspace_revision is not None or (self.device_name is not None and call.requires_device)
            for call in self.call_specs()
        )
        if local and self.claimed_by is not None:
            self.device_name = self.claimed_by
        self.claim_until = lease
        self.deadline_at = (lease or now) + (timedelta(days=1) if local else timedelta(seconds=WAVE_DEADLINE_SECONDS))

    def call_specs(self) -> list[ClientToolCallSpec]:
        """Типизированные спеки вызовов волны."""
        return [ClientToolCallSpec.model_validate(item) for item in self.calls]

    @classmethod
    async def upsert_parked(
        cls,
        *,
        task_id: str,
        company_id: str,
        user_id: str,
        session_id: str,
        flow_id: str,
        branch_id: str,
        context_id: str,
        calls: list[JsonObject],
        question: str,
        device_name: str | None,
        context_data: JsonObject,
    ) -> Self:
        """Создать или освежить pending-строку волны; вызов внутри транзакции RunTerminal.

        Повтор той же волны сохраняет аренду и дедлайн. Следующий набор
        tool_call_id в этой Task получает собственную аренду и новый дедлайн.
        """
        if company_id.strip() == "":
            raise ValueError("company_id is required")
        if task_id.strip() == "":
            raise ValueError("task_id is required")
        now = utcnow()
        existing = await cls.objects.filter(task_id=task_id).for_update().get_or_none()
        if existing is not None:
            previous_ids = [call["tool_call_id"] for call in existing.calls]
            if previous_ids == [call["tool_call_id"] for call in calls]:
                return existing
        row = cls(
            task_id=task_id,
            company_id=company_id,
            user_id=user_id,
            session_id=session_id,
            flow_id=flow_id,
            branch_id=branch_id,
            context_id=context_id,
            calls=calls,
            question=question,
            device_name=device_name,
            status=ClientToolWaveStatus.pending,
            parked_at=now,
            deadline_at=now + timedelta(seconds=WAVE_DEADLINE_SECONDS),
            claimed_by=None,
            claim_until=None,
            close_reason=None,
            closed_at=None,
            context_data=context_data,
        )
        if existing is None:
            _ = await cls.objects.create(instance=row)
            return row
        # Копируются все поля модели: список выводится из model_fields и не разъезжается
        # с таблицей при добавлении полей; task_id у обеих строк одинаковый — no-op.
        for field_name in type(existing).model_fields:
            setattr(existing, field_name, getattr(row, field_name))
        _ = await existing.save()
        return existing

    @classmethod
    async def by_task_id(cls, task_id: str) -> Self | None:
        """Строка волны по task_id. Нет строки — None. Пустой task_id — ValueError."""
        if task_id.strip() == "":
            raise ValueError("task_id is required")
        return await cls.objects.filter(task_id=task_id).first()

    @classmethod
    async def list_pending_for_user_by_parked_at_asc(
        cls,
        *,
        company_id: str,
        user_id: str,
        limit: int = 100,
    ) -> list[Self]:
        """Pending-волны владельца, ORDER BY parked_at ASC, не больше limit. limit < 1 — ValueError."""
        if limit < 1:
            raise ValueError("limit must be >= 1")
        if company_id.strip() == "":
            raise ValueError("company_id is required")
        if user_id.strip() == "":
            raise ValueError("user_id is required")
        rows = (
            await cls.objects.filter(
                company_id=company_id,
                user_id=user_id,
                status=ClientToolWaveStatus.pending,
            )
            .order_by("parked_at")
            .limit(limit)
            .all()
        )
        return [cls.model_validate(row) for row in rows]

    @classmethod
    async def _pending_for_update(cls, task_id: str) -> Self | None:
        row = await cls.objects.filter(task_id=task_id, status=ClientToolWaveStatus.pending).for_update().get_or_none()
        return cls.model_validate(row) if row is not None else None

    @classmethod
    async def _device_wave_for_update(cls, task_id: str, device_name: str, lease_id: str) -> Self | None:
        if not lease_id.strip():
            raise ValueError("lease_id is required")
        if task_id.strip() == "":
            raise ValueError("task_id is required")
        if device_name.strip() == "":
            raise ValueError("device_name is required")
        return await cls._pending_for_update(task_id)

    def _owns_lease(self, device_name: str, lease_id: str, now: datetime) -> bool:
        return self.active_claim_owner(now) == device_name and self.lease_id == lease_id

    @classmethod
    async def claim(
        cls,
        *,
        task_id: str,
        device_name: str,
        now: datetime,
        lease_id: str,
    ) -> Self | None:
        """Атомарный lease-claim: один победитель, нет check-then-act.

        Имя устройства задаёт привязку. Окно и фоновый процесс одного устройства
        конкурируют за одну аренду. Действующую аренду продлевает только refresh.
        Проигравшая гонка и нарушение условий — None. Пустые аргументы — ValueError.
        """
        claim_until = now + timedelta(seconds=CLAIM_TTL_SECONDS)
        async with atomic(using="flows"):
            wave = await cls._device_wave_for_update(task_id, device_name, lease_id)
            if wave is None:
                return None
            if wave.device_name is not None and wave.device_name != device_name:
                return None
            if wave.deadline_at <= now or wave.active_claim_owner(now) is not None:
                return None
            wave.claimed_by = device_name
            wave.lease_id = lease_id
            wave._renew_delivery(now, claim_until)
            _ = await wave.save()
            return wave

    @classmethod
    async def refresh_claim(
        cls,
        *,
        task_id: str,
        device_name: str,
        now: datetime,
        lease_id: str,
    ) -> bool:
        """Продлить lease владельцем живого claim. Потерянный/чужой/протухший — False.

        ``deadline_at`` переармируется после окончания аренды: живой исполнитель
        бессрочно держит волну (пользователь может долго думать над approval).
        """
        async with atomic(using="flows"):
            wave = await cls._device_wave_for_update(task_id, device_name, lease_id)
            if wave is None or not wave._owns_lease(device_name, lease_id, now):
                return False
            claim_until = now + timedelta(seconds=CLAIM_TTL_SECONDS)
            wave._renew_delivery(now, claim_until)
            _ = await wave.save()
            return True

    @classmethod
    async def release_claim(
        cls,
        *,
        task_id: str,
        device_name: str,
        now: datetime,
        lease_id: str,
    ) -> bool:
        """Освободить claim владельцем (коммит результатов не удался). Нет claim — False.

        Для локальной операции повторная доставка остаётся за первым исполнителем.
        """
        async with atomic(using="flows"):
            wave = await cls._device_wave_for_update(task_id, device_name, lease_id)
            if wave is None or not wave._owns_lease(device_name, lease_id, now):
                return False
            wave.claimed_by = None
            wave.lease_id = None
            wave._renew_delivery(now, None)
            _ = await wave.save()
            return True

    @classmethod
    async def list_due_by_deadline_asc(
        cls,
        *,
        now: datetime,
        limit: int = 100,
    ) -> list[Self]:
        """Просроченные незахваченные волны всех компаний, ORDER BY deadline_at ASC, не больше limit. limit < 1 — ValueError."""
        if limit < 1:
            raise ValueError("limit must be >= 1")
        rows = (
            await cls.objects.filter(
                status=ClientToolWaveStatus.pending, deadline_at__lte=now,
            )
            .order_by("deadline_at")
            .limit(limit * 4)
            .all()
        )
        waves = (cls.model_validate(row) for row in rows)
        return [wave for wave in waves if wave.active_claim_owner(now) is None][:limit]

    @classmethod
    async def list_pending_by_parked_at_asc(cls, *, limit: int = 500) -> list[Self]:
        """Все pending-волны (orphan-проход sweeper'а), ORDER BY parked_at ASC, не больше limit. limit < 1 — ValueError."""
        if limit < 1:
            raise ValueError("limit must be >= 1")
        rows = (
            await cls.objects.filter(status=ClientToolWaveStatus.pending)
            .order_by("parked_at")
            .limit(limit)
            .all()
        )
        return [cls.model_validate(row) for row in rows]

    async def _mark_closing(self, reason: ClientToolWaveCloseReason) -> None:
        self.status = ClientToolWaveStatus.closing
        self.close_reason = reason
        self.claimed_by = None
        self.claim_until = None
        self.lease_id = None
        _ = await self.save()

    @classmethod
    async def accept_results(
        cls, *, task_id: str, company_id: str, session_id: str, batch: ClientToolResultsMessage,
    ) -> None:
        """Внутри транзакции FlowDispatch. После приёма продолжение принадлежит очереди."""
        wave = await cls._pending_for_update(task_id)
        lease = batch.lease
        if wave is None and lease is None:
            # Вызовы вкладки редактора не паркуются в очереди Desktop.
            return
        if (
            wave is None or lease is None or lease.task_id != task_id
            or wave.company_id != company_id or wave.session_id != session_id
            or not wave._owns_lease(lease.device_name, lease.lease_id, utcnow())
        ):
            raise ValueError("client-tool-results: no active lease for this task and device")
        if {item.tool_call_id for item in batch.results} != {call.tool_call_id for call in wave.call_specs()}:
            raise ValueError("client-tool-results: expected all calls of the claimed wave")
        await wave._mark_closing(ClientToolWaveCloseReason.results)

    @classmethod
    async def accept_deadline(cls, *, task_id: str, parked_at: datetime) -> bool:
        """Повторная проверка под блокировкой строки в транзакции постановки продолжения."""
        wave = await cls._pending_for_update(task_id)
        now = utcnow()
        if wave is None or wave.parked_at != parked_at or wave.deadline_at > now or wave.active_claim_owner(now) is not None:
            return False
        await wave._mark_closing(ClientToolWaveCloseReason.deadline)
        return True

    @classmethod
    async def close(
        cls,
        *,
        task_id: str,
        reason: ClientToolWaveCloseReason,
    ) -> bool:
        """Закрыть волну (pending или closing → closed) идемпотентно. Уже closed — False."""
        if task_id.strip() == "":
            raise ValueError("task_id is required")
        async with atomic(using="flows"):
            row = await cls.objects.filter(task_id=task_id).for_update().get_or_none()
            if row is None:
                return False
            wave = cls.model_validate(row)
            if wave.status == ClientToolWaveStatus.closed:
                return False
            # closing-строка sweeper'а сохраняет свою причину (deadline): terminal-резюм
            # вычисляет свою по tool_result, но факт закрытия — дедлайн.
            if wave.close_reason != ClientToolWaveCloseReason.deadline:
                wave.close_reason = reason
            wave.status = ClientToolWaveStatus.closed
            wave.closed_at = utcnow()
            wave.claimed_by = None
            wave.lease_id = None
            wave.claim_until = None
            _ = await wave.save()
            return True


__all__ = [
    "CLAIM_TTL_SECONDS",
    "WAVE_DEADLINE_SECONDS",
    "ClientToolWave",
    "ClientToolWaveCloseReason",
    "ClientToolWaveStatus",
]
