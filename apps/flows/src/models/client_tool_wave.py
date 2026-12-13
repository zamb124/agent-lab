"""Durable-проекция волны client tools: parked wave → claim lease → close.

Одна строка = одна припаркованная волна ``ClientToolsInterrupt`` (local_* вызовы,
исполняемые клиентом на машине пользователя). Строка пишется в той же транзакции,
что ``RunTerminal`` ledger-событие (`in_tx_projections`), поэтому состояние волны
переживает потерю Redis; Redis хранит только presence устройств.

Claim — lease в той же строке: атомарный условный ``UPDATE`` (не check-then-act).
Пока claim жив, исполнитель продлевает его ``refresh_claim`` (keep-alive во время
approval); дедлайн всегда ``max(parked_at, claim_until) + WAVE_DEADLINE_AFTER_CLAIM_SECONDS``.
Незахваченную волну закрывает sweeper дедлайна синтетическим результатом.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index, atomic
from pydantic import field_validator

from core.a2a.client_tools import ClientToolCallSpec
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


def wave_deadline_after(now: datetime, claim_until: datetime | None) -> datetime:
    """Дедлайн волны: конец активного claim-lease (или parked_at) + 120 с."""
    base = claim_until if claim_until is not None and claim_until > now else now
    return base + timedelta(seconds=WAVE_DEADLINE_SECONDS)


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

        Повторная парковка (replay/повторный terminal того же хода) не сдвигает
        ``parked_at`` и не сбрасывает claim: строка обновляется только если её нет
        или она уже closed. Дедлайн — parked_at + 120 с.
        """
        if company_id.strip() == "":
            raise ValueError("company_id is required")
        if task_id.strip() == "":
            raise ValueError("task_id is required")
        now = utcnow()
        existing = await cls.objects.filter(task_id=task_id).first()
        if existing is not None and existing.status != ClientToolWaveStatus.closed:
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
    async def claim(
        cls,
        *,
        task_id: str,
        device_name: str,
        now: datetime,
    ) -> Self | None:
        """Атомарный lease-claim: один победитель, нет check-then-act.

        Условия: волна pending; claim свободен, истёк или принадлежит этому же
        устройству; волна либо не self-bound, либо bound этому устройству.
        Проигравшая гонка и нарушение условий — None. Пустые аргументы — ValueError.
        """
        if task_id.strip() == "":
            raise ValueError("task_id is required")
        if device_name.strip() == "":
            raise ValueError("device_name is required")
        claim_until = now + timedelta(seconds=CLAIM_TTL_SECONDS)
        deadline_at = wave_deadline_after(now, claim_until)
        async with atomic(using="flows"):
            row = await cls.objects.filter(task_id=task_id).for_update().get_or_none()
            if row is None:
                return None
            wave = cls.model_validate(row)
            if wave.status != ClientToolWaveStatus.pending:
                return None
            if wave.device_name is not None and wave.device_name != device_name:
                return None
            if (
                wave.claimed_by is not None
                and wave.claim_until is not None
                and wave.claim_until >= now
                and wave.claimed_by != device_name
            ):
                return None
            wave.claimed_by = device_name
            wave.claim_until = claim_until
            wave.deadline_at = deadline_at
            _ = await wave.save()
            return wave

    @classmethod
    async def refresh_claim(
        cls,
        *,
        task_id: str,
        device_name: str,
        now: datetime,
    ) -> bool:
        """Продлить lease владельцем живого claim. Потерянный/чужой/протухший — False.

        ``deadline_at`` переармируется на ``claim_until + 120s``: живой исполнитель
        бессрочно держит волну (пользователь может долго думать над approval).
        """
        if task_id.strip() == "":
            raise ValueError("task_id is required")
        if device_name.strip() == "":
            raise ValueError("device_name is required")
        async with atomic(using="flows"):
            row = await cls.objects.filter(task_id=task_id).for_update().get_or_none()
            if row is None:
                return False
            wave = cls.model_validate(row)
            if wave.status != ClientToolWaveStatus.pending:
                return False
            if wave.claimed_by != device_name:
                return False
            if wave.claim_until is None or wave.claim_until < now:
                return False
            claim_until = now + timedelta(seconds=CLAIM_TTL_SECONDS)
            wave.claim_until = claim_until
            wave.deadline_at = wave_deadline_after(now, claim_until)
            _ = await wave.save()
            return True

    @classmethod
    async def release_claim(
        cls,
        *,
        task_id: str,
        device_name: str,
        now: datetime,
    ) -> bool:
        """Освободить claim владельцем (коммит результатов не удался). Нет claim — False.

        Дедлайн переармируется на ``now + 120s``: волна снова доступна любому
        устройству владельца до дедлайна.
        """
        if task_id.strip() == "":
            raise ValueError("task_id is required")
        if device_name.strip() == "":
            raise ValueError("device_name is required")
        async with atomic(using="flows"):
            row = await cls.objects.filter(task_id=task_id).for_update().get_or_none()
            if row is None:
                return False
            wave = cls.model_validate(row)
            if wave.status != ClientToolWaveStatus.pending:
                return False
            if wave.claimed_by != device_name:
                return False
            wave.claimed_by = None
            wave.claim_until = None
            wave.deadline_at = now + timedelta(seconds=WAVE_DEADLINE_SECONDS)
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
                deadline_at__lte=now,
            )
            .order_by("deadline_at")
            .limit(limit * 4)
            .all()
        )
        waves = [cls.model_validate(row) for row in rows]
        due: list[Self] = []
        for wave in waves:
            if wave.status == ClientToolWaveStatus.closing:
                # Застрявший closing (worker умер до terminal) — резюм идемпотентен, повторяем.
                due.append(wave)
                continue
            if wave.status != ClientToolWaveStatus.pending:
                continue
            if (
                wave.claimed_by is None
                or wave.claim_until is None
                or wave.claim_until < now
            ):
                due.append(wave)
        return due[:limit]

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

    @classmethod
    async def begin_closing(
        cls,
        *,
        task_id: str,
        reason: ClientToolWaveCloseReason,
    ) -> bool:
        """Перевести pending → closing атомарно. Проигравший гонку/уже закрытая — False."""
        if task_id.strip() == "":
            raise ValueError("task_id is required")
        async with atomic(using="flows"):
            row = await cls.objects.filter(task_id=task_id).for_update().get_or_none()
            if row is None:
                return False
            wave = cls.model_validate(row)
            if wave.status != ClientToolWaveStatus.pending:
                return False
            wave.status = ClientToolWaveStatus.closing
            wave.close_reason = reason
            _ = await wave.save()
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
            if wave.status != ClientToolWaveStatus.closing or wave.close_reason is None:
                wave.close_reason = reason
            wave.status = ClientToolWaveStatus.closed
            wave.closed_at = utcnow()
            wave.claimed_by = None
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
