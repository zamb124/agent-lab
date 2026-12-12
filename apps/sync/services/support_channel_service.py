"""Провижининг канала поддержки: один support-канал на компанию (sync.mdc).

Tenant канала — компания-клиент. Каскадные гранты: `company:{id}#member`
(все участники клиента видят канал) и `company:system#member` (команда
платформы), кроме самой system. Идемпотентно, fail-closed с компенсацией.
"""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import uuid4

from apps.sync.models.channel import SyncChannel
from apps.sync.models.channel_company_grant import SyncChannelCompanyGrant
from apps.sync.models.channel_member import SyncChannelMember
from apps.sync.models.channels import ChannelType
from apps.sync.services.sync_channel_access_service import SyncChannelAccessService

_SYSTEM_COMPANY_ID = "system"
_SUPPORT_NAMESPACE = "default"
_SUPPORT_CHANNEL_NAME = "Поддержка"


class SupportChannelService:
    def __init__(self, channel_access: SyncChannelAccessService) -> None:
        self._channel_access: SyncChannelAccessService = channel_access

    async def find_support_for_company(self, company_id: str) -> SyncChannel | None:
        """Support-канал компании. Нет — None."""
        rows = (
            await SyncChannel.objects.filter(
                company_id=company_id,
                channel_type=ChannelType.SUPPORT.value,
            )
            .limit(1)
            .all()
        )
        if len(rows) == 0:
            return None
        return rows[0]

    async def ensure_support_channel(
        self,
        company_id: str,
        *,
        owner_user_id: str,
    ) -> SyncChannel:
        """Идемпотентно обеспечивает support-канал компании с каскадными грантами.

        Порядок fail-closed: строка канала → FGA owner → каскадные гранты
        (зеркало + tuple). Повторный вызов доводит гранты до целевого состояния.
        """
        channel = await self.find_support_for_company(company_id)
        if channel is None:
            channel = SyncChannel(
                channel_id=uuid4().hex,
                company_id=company_id,
                namespace=_SUPPORT_NAMESPACE,
                channel_type=ChannelType.SUPPORT.value,
                name=_SUPPORT_CHANNEL_NAME,
                is_private=False,
                created_at=datetime.now(UTC),
                created_by_user_id=owner_user_id,
                pinned_message_ids=[],
                transcribe_voice_messages=False,
                speech_to_chat_enabled=False,
            )
            _ = await SyncChannel.set(channel)
            try:
                await self._channel_access.sync_channel_created(
                    channel.channel_id,
                    company_id=company_id,
                    owner_user_id=owner_user_id,
                    member_user_ids=[],
                )
            except Exception:
                _ = await SyncChannel.delete_by_id(channel.channel_id)
                raise
            await SyncChannelMember.ensure_member(
                channel.channel_id, owner_user_id, company_id=company_id
            )

        await self._ensure_cascade(channel.channel_id, company_id, owner_user_id=owner_user_id)
        return channel

    async def _ensure_cascade(
        self, channel_id: str, company_id: str, *, owner_user_id: str
    ) -> None:
        """Каскад клиента и platform-команды (system), fail-closed с компенсацией зеркала."""
        cascade_ids = [company_id]
        if company_id != _SYSTEM_COMPANY_ID:
            cascade_ids.append(_SYSTEM_COMPANY_ID)
        for cascade_company_id in cascade_ids:
            await SyncChannelCompanyGrant.ensure_grant(
                channel_id, cascade_company_id, created_by_user_id=owner_user_id
            )
            try:
                await self._channel_access.set_company_grant(
                    channel_id, company_id=cascade_company_id
                )
            except Exception:
                _ = await SyncChannelCompanyGrant.delete_grant(
                    channel_id, company_id=cascade_company_id
                )
                raise

    async def resolve_support_channel_id(
        self,
        company_id: str,
        *,
        owner_user_id: str,
    ) -> str:
        """Ленивый resolve для входа из меню: ensure + channel_id."""
        channel = await self.ensure_support_channel(company_id, owner_user_id=owner_user_id)
        return channel.channel_id
