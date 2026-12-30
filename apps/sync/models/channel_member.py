"""Участник канала Sync."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Self

from oxyde import Field as DbField
from oxyde import Index, execute_raw

from core.models.platform_model import PlatformModel, instant_field
from core.utils.time import format_instant


class SyncChannelMember(PlatformModel):
    """Строка ``sync_channel_members``, алиас ``sync``, ``__global_model__``.

    В базе ключ — пара ``(channel_id, user_id)``, глобально уникальная: строка
    одна на участника независимо от его домашней компании. Инвариант —
    ``company_id`` строки всегда tenant-владелец канала (``sync_channels.company_id``),
    не компания пользователя. Oxyde хранит один ``db_pk`` — ``channel_id``.
    Строку читают и пишут фильтром ``channel_id`` и ``user_id``:
    ``save`` и PK-CRUD ``get``/``set``/``delete_by_id`` задели бы остальных участников канала.
    ``channel_id`` ссылается на ``sync_channels.channel_id`` ON DELETE CASCADE.
    В ``0001`` первичный ключ остаётся составным. Строка — зеркало настроек
    участника, не ACL: доступ решает только OpenFGA.
    """

    __database_alias__: ClassVar[str | None] = "sync"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "sync_channel_members"
        unique_together: list[tuple[str, str]] = [("channel_id", "user_id")]
        indexes: list[Index] = [
            Index(["company_id"]),
        ]

    channel_id: str = DbField(db_pk=True, max_length=64)
    user_id: str = DbField(max_length=64)
    company_id: str = DbField(max_length=100)
    last_read_at: datetime | None = instant_field(default=None)
    last_read_message_id: str | None = DbField(default=None, max_length=64)
    notifications_muted: bool = DbField(default=False)

    @classmethod
    async def list_unordered_user_ids(
        cls,
        channel_id: str,
    ) -> list[str]:
        """user_id материализованных участников канала. Порядка нет. Нет строк — []."""
        rows = await cls.objects.filter(
            channel_id=channel_id,
        ).all()
        return [row.user_id for row in rows]

    @classmethod
    async def ensure_member(
        cls,
        channel_id: str,
        user_id: str,
        *,
        company_id: str,
    ) -> None:
        """Создаёт строку участника, если её нет. Существующую не меняет.

        ``company_id`` — tenant-владелец канала, не компания пользователя.
        """
        _ = await execute_raw(
            """INSERT INTO sync_channel_members (channel_id, user_id, company_id, notifications_muted)
            VALUES ($1, $2, $3, false) ON CONFLICT (channel_id, user_id) DO NOTHING""",
            [channel_id, user_id, company_id],
            using="sync",
        )

    @classmethod
    async def delete_by_user(
        cls,
        channel_id: str,
        user_id: str,
    ) -> bool:
        """Удаляет строку участника канала. Нет строки — False. Удалена одна строка — True."""
        existing = await cls.objects.filter(
            channel_id=channel_id,
            user_id=user_id,
        ).get_or_none()
        if existing is None:
            return False
        deleted = await cls.objects.filter(
            channel_id=channel_id,
            user_id=user_id,
        ).delete()
        return deleted == 1

    @classmethod
    async def update_last_read_at(
        cls,
        channel_id: str,
        user_id: str,
        at: datetime,
        *,
        message_id: str,
    ) -> bool:
        """Advance the read cursor atomically. An older or equal receipt is a no-op."""
        advanced = await execute_raw(
            """UPDATE sync_channel_members
            SET last_read_at = $3::text::timestamptz, last_read_message_id = $4
            WHERE channel_id = $1 AND user_id = $2 AND (
                last_read_at IS NULL OR (last_read_at, last_read_message_id) < ($3::text::timestamptz, $4)
            ) RETURNING user_id""",
            [channel_id, user_id, format_instant(at), message_id],
            using="sync",
        )
        if advanced:
            return True
        if await cls.find_membership(channel_id, user_id) is None:
            raise ValueError(f"Channel member not found: channel_id={channel_id}, user_id={user_id}.")
        return False

    @classmethod
    async def muted_users(cls, channel_id: str, user_ids: list[str]) -> set[str]:
        rows = await cls.objects.filter(
            channel_id=channel_id, user_id__in=user_ids, notifications_muted=True,
        ).all()
        return {row.user_id for row in rows}

    @classmethod
    async def is_notifications_muted(
        cls,
        channel_id: str,
        user_id: str,
    ) -> bool:
        """Флаг notifications_muted участника. Нет строки — ValueError."""
        row = await cls.objects.filter(
            channel_id=channel_id,
            user_id=user_id,
        ).get_or_none()
        if row is None:
            raise ValueError(
                f"Channel member not found: channel_id={channel_id}, user_id={user_id}."
            )
        return row.notifications_muted

    @classmethod
    async def update_notifications_muted(
        cls,
        channel_id: str,
        user_id: str,
        muted: bool,
    ) -> None:
        """Пишет notifications_muted участника. Нет строки — ValueError. Обновление не одной строки — ValueError."""
        updated = await cls.objects.filter(
            channel_id=channel_id,
            user_id=user_id,
        ).update(using="sync", notifications_muted=muted)
        if updated != 1:
            raise ValueError(
                f"Channel member not found: channel_id={channel_id}, user_id={user_id}."
            )

    @classmethod
    async def viewer_settings(cls, user_id: str, channel_ids: list[str]) -> dict[str, Self]:
        """Настройки зрителя на уже авторизованной странице каналов."""
        if not channel_ids:
            return {}
        rows = await cls.objects.filter(user_id=user_id, channel_id__in=channel_ids).all()
        return {row.channel_id: row for row in rows}

    @classmethod
    async def find_membership(
        cls,
        channel_id: str,
        user_id: str,
    ) -> Self | None:
        """Строка участника канала. Нет строки — None."""
        return await cls.objects.filter(
            channel_id=channel_id,
            user_id=user_id,
        ).get_or_none()

    @classmethod
    async def list_all_by_channel_id_and_user_id_asc(cls, *, limit: int | None) -> list[Self]:
        """Все строки участников, ORDER BY channel_id, user_id ASC. limit is None не ограничивает."""
        ordered = cls.objects.order_by("channel_id", "user_id")
        if limit is None:
            return await ordered.all()
        return await ordered.limit(limit).all()
