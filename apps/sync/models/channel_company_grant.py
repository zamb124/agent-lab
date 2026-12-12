"""Каскадный грант канала Sync целой компании."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import ClassVar, Self

from oxyde import Field as DbField

from core.models.platform_model import PlatformModel


def _utcnow() -> datetime:
    return datetime.now(UTC)


class SyncChannelCompanyGrant(PlatformModel):
    """Строка ``sync_channel_company_grants``, алиас ``sync``, ``__global_model__``.

    SQL-зеркало FGA tuple ``company:{id}#member → member`` канала для
    перечисления и backfill; никогда не Check (authorization.mdc п. 8).
    В базе ключ — пара ``(channel_id, company_id)``; Oxyde хранит один
    ``db_pk`` — ``channel_id``, чтение и запись — фильтром пары.
    """

    __database_alias__: ClassVar[str | None] = "sync"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "sync_channel_company_grants"
        unique_together: list[tuple[str, str]] = [("channel_id", "company_id")]

    channel_id: str = DbField(db_pk=True, max_length=64)
    company_id: str = DbField(max_length=100)
    created_by_user_id: str = DbField(max_length=64)
    created_at: datetime = DbField(default_factory=_utcnow)

    @classmethod
    async def ensure_grant(
        cls,
        channel_id: str,
        company_id: str,
        *,
        created_by_user_id: str,
    ) -> None:
        """Создаёт строку гранта при отсутствии. Существующую не меняет."""
        existing = await cls.objects.filter(
            channel_id=channel_id,
            company_id=company_id,
        ).get_or_none()
        if existing is not None:
            return
        row = cls(
            channel_id=channel_id,
            company_id=company_id,
            created_by_user_id=created_by_user_id,
        )
        _ = await cls.objects.create(instance=row)

    @classmethod
    async def delete_grant(cls, channel_id: str, company_id: str) -> int:
        """Удаляет грант пары. Возвращает число удалённых строк."""
        return await cls.objects.filter(
            channel_id=channel_id,
            company_id=company_id,
        ).delete()

    @classmethod
    async def delete_for_channel(cls, channel_id: str) -> int:
        """Удаляет все гранты канала. Возвращает число удалённых строк."""
        return await cls.objects.filter(channel_id=channel_id).delete()

    @classmethod
    async def list_company_ids_for_channel_asc(cls, channel_id: str) -> list[str]:
        """company_id грантованных компаний канала, ASC. Нет грантов — []."""
        rows = await cls.objects.filter(channel_id=channel_id).order_by("company_id").all()
        return [row.company_id for row in rows]

    @classmethod
    async def list_all_by_channel_id_asc(cls, *, limit: int | None) -> list[Self]:
        """Все строки грантов, ORDER BY channel_id ASC. limit is None не ограничивает."""
        ordered = cls.objects.order_by("channel_id")
        if limit is None:
            return await ordered.all()
        return await ordered.limit(limit).all()

    @classmethod
    async def list_channel_ids_for_companies(cls, company_ids: list[str]) -> list[str]:
        """channel_id каналов, грантованных любой из компаний. Пустой список компаний — []."""
        if len(company_ids) == 0:
            return []
        rows = await cls.objects.filter(company_id__in=company_ids).all()
        return sorted({row.channel_id for row in rows})
