"""Ссылка-приглашение канала Sync."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index

from core.models.platform_model import PlatformModel


def _utcnow() -> datetime:
    return datetime.now(UTC)


class SyncChannelInvite(PlatformModel):
    """Строка ``sync_channel_invites``, алиас ``sync``, ``__global_model__``.

    Одна постоянная ссылка на канал: ``channel_id`` — первичный ключ.
    ``link_token`` — публичный секрет ссылки, unique. Пустой
    ``allowed_company_ids`` — вступление открыто пользователям любой компании.
    ``company_id`` — tenant-владелец канала (placement, не ACL).
    """

    __database_alias__: ClassVar[str | None] = "sync"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "sync_channel_invites"
        indexes: list[Index] = [
            Index(["link_token"]),
        ]

    channel_id: str = DbField(db_pk=True, max_length=64)
    company_id: str = DbField(max_length=100)
    link_token: str = DbField(max_length=64)
    invite_enabled: bool = DbField(default=True)
    allowed_company_ids: list[str] = DbField(default_factory=list, db_type="JSONB")
    created_by_user_id: str = DbField(max_length=64)
    created_at: datetime = DbField(default_factory=_utcnow)
    updated_at: datetime = DbField(default_factory=_utcnow)

    @classmethod
    async def by_link_token(cls, link_token: str) -> Self | None:
        """Строка приглашения по токену ссылки. Нет строки — None."""
        return await cls.objects.filter(link_token=link_token).get_or_none()

    @classmethod
    async def for_channel(cls, channel_id: str) -> Self | None:
        """Строка приглашения канала. Нет строки — None."""
        return await cls.objects.filter(channel_id=channel_id).get_or_none()

    @classmethod
    async def ensure_for_channel(
        cls,
        channel_id: str,
        *,
        company_id: str,
        link_token: str,
        created_by_user_id: str,
    ) -> Self:
        """Создаёт приглашение канала при отсутствии. Существующую строку не меняет."""
        existing = await cls.for_channel(channel_id)
        if existing is not None:
            return existing
        row = cls(
            channel_id=channel_id,
            company_id=company_id,
            link_token=link_token,
            invite_enabled=True,
            allowed_company_ids=[],
            created_by_user_id=created_by_user_id,
        )
        _ = await cls.objects.create(instance=row)
        return row

    @classmethod
    async def update_settings(
        cls,
        channel_id: str,
        *,
        invite_enabled: bool,
        allowed_company_ids: list[str],
        link_token: str,
    ) -> None:
        """Перезаписывает настройки приглашения и токен. Нет строки — no-op."""
        _ = await cls.objects.filter(channel_id=channel_id).update(
            invite_enabled=invite_enabled,
            allowed_company_ids=allowed_company_ids,
            link_token=link_token,
            updated_at=_utcnow(),
        )

    @classmethod
    async def delete_for_channel(cls, channel_id: str) -> int:
        """Удаляет приглашение канала. Возвращает число удалённых строк."""
        return await cls.objects.filter(channel_id=channel_id).delete()
