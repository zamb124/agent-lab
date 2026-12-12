"""REST-зеркала команд channel invites по токену ссылки."""

from fastapi import APIRouter

from apps.sync.di import Di
from apps.sync.realtime.operations import (
    ChannelInvitesJoinPayload,
    ChannelInvitesPreviewPayload,
    op_channel_invites_join,
    op_channel_invites_preview,
)
from apps.sync.services.channel_invite_service import (
    ChannelInviteJoinResult,
    ChannelInvitePreview,
)
from core.context import require_context

router = APIRouter()


@router.get("/{link_token}/preview", response_model=ChannelInvitePreview)
async def preview_channel_invite(di: Di, link_token: str) -> ChannelInvitePreview:
    user = require_context().user
    return await op_channel_invites_preview(
        ChannelInvitesPreviewPayload(link_token=link_token),
        user=user,
        di=di,
    )


@router.post("/{link_token}/join", response_model=ChannelInviteJoinResult)
async def join_channel_invite(di: Di, link_token: str) -> ChannelInviteJoinResult:
    user = require_context().user
    return await op_channel_invites_join(
        ChannelInvitesJoinPayload(link_token=link_token),
        user=user,
        di=di,
    )
