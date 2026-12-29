"""Звонок Sync."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index

from core.errors.boundary import PlatformNotFoundError
from core.models.platform_model import PlatformModel, instant_field
from core.utils.time import utcnow


class SyncCall(PlatformModel):
    """Строка ``sync_calls``, алиас ``sync``, ``__global_model__``.

    ``channel_id`` ссылается на ``sync_channels.channel_id``, ON DELETE CASCADE.
    В ``0001`` этот внешний ключ остаётся. Ответ API — ``CallRead``: там участники
    и закрытые ``mode``/``status``, которых нет колонками в том же виде.
    """

    __database_alias__: ClassVar[str | None] = "sync"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "sync_calls"
        indexes: list[Index] = [
            Index(["company_id"]),
            Index(["channel_id"]),
            Index(["status"]),
        ]

    call_id: str = DbField(db_pk=True, max_length=64)
    company_id: str = DbField(max_length=100)
    channel_id: str = DbField(max_length=64)
    mode: str = DbField(max_length=8)
    call_type: str = DbField(max_length=8)
    created_by_user_id: str = DbField(max_length=64)
    status: str = DbField(default="ringing", max_length=16)
    livekit_room_name: str | None = DbField(default=None, max_length=128)
    started_at: datetime | None = instant_field(default=None)
    ended_at: datetime | None = instant_field(default=None)
    created_at: datetime = instant_field(default_factory=utcnow)

    @classmethod
    async def require_call(cls, call_id: str) -> SyncCall:
        """Звонок по PK. Нет строки — PlatformNotFoundError. Tenant — ``row.company_id``."""
        row = await cls.objects.filter(call_id=call_id).get_or_none()
        if row is None:
            raise PlatformNotFoundError(f"Call {call_id} not found", error_code="not_found")
        return row

    @classmethod
    async def mark_call_status(
        cls,
        call_id: str,
        status: str,
        *,
        started_at: datetime | None = None,
        ended_at: datetime | None = None,
    ) -> None:
        query = cls.objects.filter(call_id=call_id)
        if started_at is not None and ended_at is not None:
            raise ValueError("call status patch sets both started_at and ended_at")
        if started_at is not None:
            _ = await query.update(using="sync", status=status, started_at=started_at)
            return
        if ended_at is not None:
            _ = await query.update(using="sync", status=status, ended_at=ended_at)
            return
        raise ValueError("call status patch requires started_at or ended_at")

    @classmethod
    async def assign_admin(cls, call_id: str, user_id: str) -> None:
        _ = await cls.objects.filter(call_id=call_id).update(
            using="sync", created_by_user_id=user_id
        )

    @classmethod
    async def use_sfu(cls, call_id: str) -> None:
        """Однонаправленное решение. Повтор и запоздалый отчёт не открывают звонок."""
        _ = await cls.objects.filter(
            call_id=call_id, mode="p2p", status__in=["ringing", "active"]
        ).update(using="sync", mode="sfu")

    @classmethod
    async def open_in_channels(cls, channel_ids: list[str]) -> list[Self]:
        if not channel_ids:
            return []
        return await cls.objects.filter(channel_id__in=channel_ids, status__in=["ringing", "active"]).all()

    @classmethod
    async def open_before_by_created_at_asc(cls, before: datetime) -> list[Self]:
        return await cls.objects.filter(
            status__in=["ringing", "active"], created_at__lt=before,
        ).order_by("created_at").all()

    @classmethod
    async def find_open_in_channel(cls, channel_id: str) -> Self | None:
        return await cls.objects.filter(
            channel_id=channel_id,
            status__in=["ringing", "active"],
        ).get_or_none()
