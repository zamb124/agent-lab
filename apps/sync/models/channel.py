"""Канал Sync и строка настроек участника."""

from __future__ import annotations

from datetime import datetime
from typing import ClassVar, Self
from uuid import uuid4

from oxyde import Field as DbField
from oxyde import Index, Q, execute_raw

from apps.sync.models.channel_company_grant import SyncChannelCompanyGrant
from apps.sync.models.channel_member import SyncChannelMember
from apps.sync.models.channels import ChannelType
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.models.platform_model import PlatformModel, instant_field
from core.utils.time import utcnow


class SyncChannel(PlatformModel):
    """Строка ``sync_channels``, алиас ``sync``, ``__global_model__``.

    Первичный ключ ``channel_id``. Вид канала — ``channel_type``.
    Ответ API — ``ChannelRead``: там peer,
    непрочитанные и превью ленты, которых нет в колонках.
    """

    __database_alias__: ClassVar[str | None] = "sync"
    __global_model__: ClassVar[bool] = True

    class Meta:
        is_table: bool = True
        table_name: str = "sync_channels"
        indexes: list[Index] = [
            Index(["company_id"]),
            Index(["company_id", "namespace"]),
            Index(["company_id"], unique=True, where="channel_type = 'support' AND support_requester_id IS NULL", name="uq_sync_support_company"),
            Index(["company_id", "support_requester_id"], unique=True, where="support_requester_id IS NOT NULL", name="uq_sync_support_requester"),
        ]

    channel_id: str = DbField(db_pk=True, max_length=64)
    company_id: str = DbField(max_length=100)
    namespace: str = DbField(max_length=100)
    channel_type: str = DbField(max_length=32)
    support_requester_id: str | None = DbField(default=None, max_length=64)
    created_by_user_id: str = DbField(max_length=64)
    name: str | None = DbField(default=None, max_length=255)
    is_private: bool = DbField(default=False)
    avatar_url: str | None = DbField(default=None, db_type="TEXT")
    created_at: datetime = instant_field(default_factory=utcnow)
    pinned_message_ids: list[str] = DbField(default_factory=list, db_type="JSONB")
    transcribe_voice_messages: bool = DbField(default=False)
    speech_to_chat_enabled: bool = DbField(default=False)

    @classmethod
    async def list_support_by_channel_id_asc(cls, company_id: str) -> list[Self]:
        return await cls.objects.filter(
            company_id=company_id, channel_type=ChannelType.SUPPORT.value,
        ).order_by("channel_id").all()

    @classmethod
    async def ensure_support(cls, company_id: str, *, created_by_user_id: str, private: bool) -> Self:
        """Под блокировкой транзакции провижининга сохраняет исходный ID канала."""
        _ = await execute_raw(
            "SELECT pg_advisory_xact_lock(hashtextextended($1, 0)) IS NULL AS locked",
            [f"sync:support:{company_id}"],
            using="sync",
        )
        requester = created_by_user_id if private else None
        existing = await cls.objects.filter(
            company_id=company_id, channel_type=ChannelType.SUPPORT.value, support_requester_id=requester
        ).get_or_none()
        if existing is not None:
            return existing
        channel = cls(
            company_id=company_id,
            channel_id=uuid4().hex,
            namespace="default",
            channel_type=ChannelType.SUPPORT.value,
            created_by_user_id=created_by_user_id,
            is_private=private,
            support_requester_id=requester,
        )
        _ = await cls.set(channel)
        return channel

    @classmethod
    async def save_changed(
        cls, channel: Self, changes: dict[str, str | bool | None], *, expected_name: str | None,
    ) -> Self | None:
        """Write just the reviewed fields. A concurrent rename invalidates a restore."""
        target = cls.objects.filter(company_id=channel.company_id, channel_id=channel.channel_id)
        if expected_name is not None:
            target = target.filter(name=expected_name)
        rows = await target.update(using="sync", returning=True, client=None, **changes)
        return rows[0] if rows else None

    @classmethod
    async def support_channels(cls) -> list[Self]:
        return await cls.objects.filter(channel_type=ChannelType.SUPPORT.value).all()

    @classmethod
    async def customer_support_channels(cls, company_id: str, requester: str | None) -> list[Self]:
        audience = Q(support_requester_id__isnull=True)
        if requester:
            audience = audience | Q(support_requester_id=requester)
        return await cls.objects.filter(
            company_id=company_id, channel_type=ChannelType.SUPPORT.value,
        ).filter(audience).all()

    @classmethod
    async def support_by_ids(cls, ids: set[str]) -> list[Self]:
        if not ids:
            return []
        return await cls.objects.filter(channel_type=ChannelType.SUPPORT.value, channel_id__in=sorted(ids)).all()

    @classmethod
    async def by_channel_id(cls, company_id: str, channel_id: str) -> Self | None:
        """Канал компании по channel_id. Нет строки или чужая компания — None. Пустые company_id и channel_id ValueError не дают."""
        return await cls.objects.filter(
            channel_id=channel_id,
            company_id=company_id,
        ).get_or_none()

    @classmethod
    async def list_by_name_in_namespace_asc(
        cls,
        namespace: str,
        *,
        company_id: str,
        limit: int,
        offset: int,
    ) -> list[Self]:
        """Каналы компании в namespace, ORDER BY name ASC, окно limit и offset."""
        return (
            await cls.objects.filter(
                company_id=company_id,
                namespace=namespace,
            )
            .order_by("name")
            .limit(limit)
            .offset(offset)
            .all()
        )

    @classmethod
    async def list_member_channels_unified_by_type_and_name_asc(
        cls,
        user_id: str,
        *,
        company_ids: list[str],
        active_company_id: str,
        namespace: str | None,
        limit: int | None,
        offset: int,
    ) -> list[Self]:
        """Каналы всех членств пользователя ORDER BY channel_type, name ASC, окно limit и offset.

        Кандидаты — прямые member-строки пользователя (любого tenant) UNION
        каналы, каскадно грантованные компаниям из company_ids. Фильтр
        namespace применяется только к каналам активной компании: чужой
        namespace у пользователя не существует. Нет членств — [].
        """
        member_rows = await SyncChannelMember.objects.filter(user_id=user_id).all()
        direct_ids = {row.channel_id for row in member_rows}
        grant_ids = set(await SyncChannelCompanyGrant.list_channel_ids_for_companies(company_ids))
        private = cls.objects.filter(support_requester_id__isnull=False)
        if SYSTEM_COMPANY_ID not in company_ids:
            private = private.filter(support_requester_id=user_id)
        personal = {row.channel_id for row in await private.all()}
        channel_ids = sorted(direct_ids | grant_ids | personal)
        if len(channel_ids) == 0:
            return []
        rows = cls.objects.filter(channel_id__in=channel_ids)
        if namespace is not None:
            rows = rows.filter(Q(namespace=namespace) | ~Q(company_id=active_company_id))
        ordered = rows.order_by("channel_type", "name", "channel_id").offset(offset)
        if limit is not None:
            ordered = ordered.limit(limit)
        return await ordered.all()

    @classmethod
    async def list_for_both_members_by_type_and_name_asc(
        cls,
        user_id_a: str,
        user_id_b: str,
        *,
        limit: int | None,
        offset: int,
    ) -> list[Self]:
        """Каналы любого tenant, где оба user_id есть среди участников, ORDER BY channel_type, name, channel_id ASC. Окно limit и offset. Нет общего канала — []. limit и offset в теле не проверяются."""
        rows_a = await SyncChannelMember.objects.filter(
            user_id=user_id_a,
        ).all()
        rows_b = await SyncChannelMember.objects.filter(
            user_id=user_id_b,
        ).all()
        ids_b = {row.channel_id for row in rows_b}
        shared = [row.channel_id for row in rows_a if row.channel_id in ids_b]
        if len(shared) == 0:
            return []
        query = cls.objects.filter(channel_id__in=shared).order_by("channel_type", "name", "channel_id").offset(offset)
        if limit is not None:
            query = query.limit(limit)
        return await query.all()

    @classmethod
    async def list_by_name_asc(
        cls,
        company_id: str,
        query: str,
        *,
        limit: int,
    ) -> list[Self]:
        """Каналы компании, ORDER BY name ASC, не больше limit. Пустой query не фильтрует имя."""
        rows = cls.objects.filter(company_id=company_id)
        if query != "":
            rows = rows.filter(name__icontains=query)
        return await rows.order_by("name").limit(limit).all()

    @classmethod
    async def update_name(cls, channel: Self, name: str) -> Self:
        """Пишет name переданной строки и сохраняет её. Повтор с тем же именем пишет его снова."""
        channel.name = name
        _ = await channel.save(using="sync")
        return channel

    @classmethod
    async def update_pinned_message_ids(
        cls,
        channel_id: str,
        message_ids: list[str],
    ) -> None:
        """Пишет pinned_message_ids канала. Нет строки — ничего не меняет."""
        _ = await cls.objects.filter(
            channel_id=channel_id,
        ).update(using="sync", pinned_message_ids=message_ids)

    @classmethod
    async def list_all_by_channel_id_asc(cls, *, limit: int | None) -> list[Self]:
        """Все каналы, ORDER BY channel_id ASC. limit is None не ограничивает."""
        ordered = cls.objects.order_by("channel_id")
        if limit is None:
            return await ordered.all()
        return await ordered.limit(limit).all()
