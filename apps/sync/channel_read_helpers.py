"""Сборка ChannelRead из сущностей БД (API и handlers)."""

from __future__ import annotations

from apps.sync.models.channel import SyncChannel
from apps.sync.models.channel_member import SyncChannelMember
from apps.sync.models.channels import ChannelRead, ChannelType
from apps.sync.models.common import UserBrief
from apps.sync.models.lane_preview import ChannelLaneSummary
from apps.sync.services.sync_channel_access_service import SyncChannelAccessService
from core.models.identity_models import Company, User


async def _user_brief(user_id: str, *, resolve_user: bool) -> UserBrief:
    display_name = user_id
    avatar_url = None
    if resolve_user:
        u = await User.get(user_id)
        if u is not None:
            display_name = u.name
            avatar_url = u.avatar_url
    return UserBrief(user_id=user_id, display_name=display_name, avatar_url=avatar_url)


async def channel_read_from_entity(
    entity: SyncChannel,
    *,
    viewer_user_id: str,
    channel_access: SyncChannelAccessService,
    resolve_user: bool,
    lane_summary: ChannelLaneSummary | None = None,
    owner_company_name: str | None = None,
) -> ChannelRead:
    """Строит ChannelRead; для direct подставляет peer (любой участник кроме viewer).

    ``owner_company_name`` — имя tenant-компании, если уже разрешено вызывающим
    (batch в списках); None — разрешается точечным ``Company.get``.
    """
    summ = lane_summary or ChannelLaneSummary(
        unread_count=0,
        last_message_preview=None,
        last_message_at=None,
        mention_unread_count=0,
    )
    pids = entity.pinned_message_ids
    peer: UserBrief | None = None
    peer_membership = None
    if entity.channel_type == ChannelType.DIRECT.value:
        member_ids = await channel_access.list_member_user_ids(entity.channel_id)
        others = [uid for uid in member_ids if uid != viewer_user_id]
        if len(others) >= 1:
            peer = await _user_brief(others[0], resolve_user=resolve_user)
            peer_membership = await SyncChannelMember.find_membership(entity.channel_id, others[0])
    membership = await SyncChannelMember.find_membership(entity.channel_id, viewer_user_id)
    notifications_muted = membership.notifications_muted if membership is not None else False
    membership_kind = "direct" if membership is not None else "company_cascade"
    if owner_company_name is None:
        owner_company = await Company.get(entity.company_id)
        owner_company_name = owner_company.name if owner_company is not None else None
    return ChannelRead(
        channel_id=entity.channel_id,
        namespace=entity.namespace,
        type=ChannelType(entity.channel_type),
        name=entity.name,
        is_private=entity.is_private,
        created_at=entity.created_at,
        created_by_user_id=entity.created_by_user_id,
        pinned_message_ids=pids,
        peer=peer,
        avatar_url=entity.avatar_url,
        unread_count=summ.unread_count,
        mention_unread_count=summ.mention_unread_count,
        last_message_id=summ.last_message_id,
        last_message_preview=summ.last_message_preview,
        last_message_at=summ.last_message_at,
        last_read_at=membership.last_read_at if membership else None,
        last_read_message_id=membership.last_read_message_id if membership else None,
        peer_last_read_at=peer_membership.last_read_at if peer_membership else None,
        peer_last_read_message_id=peer_membership.last_read_message_id if peer_membership else None,
        notifications_muted=notifications_muted,
        transcribe_voice_messages=entity.transcribe_voice_messages,
        speech_to_chat_enabled=entity.speech_to_chat_enabled,
        company_id=entity.company_id,
        owner_company_name=owner_company_name,
        membership_kind=membership_kind,
    )


def channel_read_entity_minimal(entity: SyncChannel) -> ChannelRead:
    """ChannelRead без peer (ответ команд создания до полной выборки)."""
    pids = entity.pinned_message_ids
    return ChannelRead(
        channel_id=entity.channel_id,
        namespace=entity.namespace,
        type=ChannelType(entity.channel_type),
        name=entity.name,
        is_private=entity.is_private,
        created_at=entity.created_at,
        created_by_user_id=entity.created_by_user_id,
        pinned_message_ids=pids,
        peer=None,
        avatar_url=entity.avatar_url,
        unread_count=0,
        mention_unread_count=0,
        last_message_preview=None,
        last_message_at=None,
        peer_last_read_at=None,
        notifications_muted=False,
        transcribe_voice_messages=entity.transcribe_voice_messages,
        speech_to_chat_enabled=entity.speech_to_chat_enabled,
        company_id=entity.company_id,
        owner_company_name=None,
        membership_kind="direct",
    )
