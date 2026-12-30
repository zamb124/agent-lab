"""Ссылки-приглашения каналов и каскадные гранты компаний (sync.mdc).

Одна постоянная ссылка на канал с rotate; whitelist компаний (пустой — все).
Join — мгновенный: ensure_member + FGA fail-closed с компенсацией.
"""

from __future__ import annotations

from datetime import timedelta
from uuid import uuid4

from pydantic import Field

from apps.sync.events import event_channel_member_added
from apps.sync.models.channel import SyncChannel
from apps.sync.models.channel_company_grant import SyncChannelCompanyGrant
from apps.sync.models.channel_invite import SyncChannelInvite
from apps.sync.models.channel_member import SyncChannelMember
from apps.sync.services.channel_scope import load_channel_row, require_channel_scope
from apps.sync.services.sync_channel_access_service import SyncChannelAccessService
from core.authz.models import AuthzObject
from core.authz.service import AuthzService
from core.events import publish_events
from core.models import StrictBaseModel
from core.models.identity_models import Company, User
from core.short_links.service import ShortLinkService
from core.utils.time import utcnow
from core.websocket import WsCommandError

# Типы каналов, где приглашения и гранты не имеют смысла или заморожены провижинингом.
_INVITELESS_TYPES: frozenset[str] = frozenset({"direct", "calendar_meeting", "support"})

_INVITE_LINK_TTL = timedelta(days=3650)


class ChannelInviteRead(StrictBaseModel):
    channel_id: str
    invite_enabled: bool
    allowed_company_ids: list[str]
    allowed_company_subdomains: list[str]
    join_url: str | None


class ChannelInvitePreview(StrictBaseModel):
    channel_id: str
    channel_name: str | None
    company_name: str | None
    already_member: bool


class ChannelInviteJoinResult(StrictBaseModel):
    channel_id: str


class ChannelInviteUpdate(StrictBaseModel):
    invite_enabled: bool = Field(default=True)
    allowed_subdomains: list[str] = Field(default_factory=list)
    rotate: bool = Field(default=False)


class ChannelCompanyGrantsRead(StrictBaseModel):
    channel_id: str
    company_ids: list[str]
    subdomains: list[str]


class ChannelCompanyGrantsUpdate(StrictBaseModel):
    subdomains: list[str] = Field(default_factory=list)


def _guard_inviteable(channel: SyncChannel) -> None:
    if channel.channel_type in _INVITELESS_TYPES:
        raise WsCommandError(
            "ws_invalid_payload",
            f"Invites are not available for {channel.channel_type} channels.",
            error_code="ws_invalid_payload",
        )


def _guard_grants_editable(channel: SyncChannel) -> None:
    """Гранты support-канала заморожены провижинингом (sync.mdc): каскады
    клиента и system выставляет ensure_support_channel, ручное редактирование
    открывало бы доступ посторонним компаниям в чужую поддержку."""
    if channel.channel_type == "support":
        raise WsCommandError(
            "ws_invalid_payload",
            "Company grants of support channels are managed by provisioning.",
            error_code="ws_invalid_payload",
        )


class ChannelInviteService:
    def __init__(
        self,
        authz: AuthzService,
        channel_access: SyncChannelAccessService,
        short_links: ShortLinkService,
    ) -> None:
        self._authz: AuthzService = authz
        self._channel_access: SyncChannelAccessService = channel_access
        self._short_links: ShortLinkService = short_links

    async def _require_admin_channel(self, channel_id: str, user_id: str) -> SyncChannel:
        scope = await require_channel_scope(
            channel_id, user_id=user_id, authz=self._authz, relation="admin"
        )
        return scope.channel

    async def _resolve_subdomains(self, subdomains: list[str]) -> tuple[list[str], list[str]]:
        """subdomain → company_id. Неизвестный subdomain — ws_invalid_payload."""
        company_ids: list[str] = []
        resolved_subdomains: list[str] = []
        for raw in subdomains:
            subdomain = raw.strip().lower()
            if subdomain == "":
                continue
            company = await Company.by_subdomain(subdomain)
            if company is None:
                raise WsCommandError(
                    "ws_invalid_payload",
                    f"Unknown company subdomain: {subdomain}",
                    error_code="ws_invalid_payload",
                )
            if company.company_id not in company_ids:
                company_ids.append(company.company_id)
                resolved_subdomains.append(subdomain)
        return company_ids, resolved_subdomains

    async def _subdomains_for(self, company_ids: list[str]) -> list[str]:
        out: list[str] = []
        for company_id in company_ids:
            company = await Company.get(company_id)
            if company is not None and company.subdomain is not None:
                out.append(company.subdomain)
        return out

    async def _public_url(self, invite: SyncChannelInvite) -> str | None:
        if not invite.invite_enabled:
            return None
        expires = utcnow() + _INVITE_LINK_TTL
        return await self._short_links.mint_sync_channel_invite(
            invite.link_token, expires, invite.company_id
        )

    async def get_settings(self, *, channel_id: str, user_id: str) -> ChannelInviteRead:
        channel = await self._require_admin_channel(channel_id, user_id)
        _guard_inviteable(channel)
        invite = await SyncChannelInvite.ensure_for_channel(
            channel.channel_id,
            company_id=channel.company_id,
            link_token=uuid4().hex,
            created_by_user_id=user_id,
        )
        return ChannelInviteRead(
            channel_id=channel.channel_id,
            invite_enabled=invite.invite_enabled,
            allowed_company_ids=list(invite.allowed_company_ids),
            allowed_company_subdomains=await self._subdomains_for(list(invite.allowed_company_ids)),
            join_url=await self._public_url(invite),
        )

    async def update_settings(
        self,
        *,
        channel_id: str,
        body: ChannelInviteUpdate,
        user_id: str,
    ) -> ChannelInviteRead:
        channel = await self._require_admin_channel(channel_id, user_id)
        _guard_inviteable(channel)
        invite = await SyncChannelInvite.ensure_for_channel(
            channel.channel_id,
            company_id=channel.company_id,
            link_token=uuid4().hex,
            created_by_user_id=user_id,
        )
        company_ids, _subdomains = await self._resolve_subdomains(body.allowed_subdomains)
        link_token = uuid4().hex if body.rotate else invite.link_token
        await SyncChannelInvite.update_settings(
            channel.channel_id,
            invite_enabled=body.invite_enabled,
            allowed_company_ids=company_ids,
            link_token=link_token,
        )
        fresh = await SyncChannelInvite.for_channel(channel.channel_id)
        if fresh is None:
            raise WsCommandError("internal", "Invite row missing.", error_code="internal")
        return ChannelInviteRead(
            channel_id=channel.channel_id,
            invite_enabled=fresh.invite_enabled,
            allowed_company_ids=list(fresh.allowed_company_ids),
            allowed_company_subdomains=await self._subdomains_for(list(fresh.allowed_company_ids)),
            join_url=await self._public_url(fresh),
        )

    async def preview(self, *, link_token: str, user_id: str) -> ChannelInvitePreview:
        invite = await SyncChannelInvite.by_link_token(link_token)
        if invite is None or not invite.invite_enabled:
            raise WsCommandError("not_found", "Invite not found.", error_code="not_found")
        channel = await load_channel_row(invite.channel_id)
        if channel is None:
            raise WsCommandError("not_found", "Invite not found.", error_code="not_found")
        already = await self._channel_access.can_view(channel.channel_id, user_id=user_id)
        company = await Company.get(channel.company_id)
        return ChannelInvitePreview(
            channel_id=channel.channel_id,
            channel_name=channel.name,
            company_name=company.name if company is not None else None,
            already_member=already,
        )

    async def join(self, *, link_token: str, user: User) -> ChannelInviteJoinResult:
        invite = await SyncChannelInvite.by_link_token(link_token)
        if invite is None or not invite.invite_enabled:
            raise WsCommandError("not_found", "Invite not found.", error_code="not_found")
        channel = await load_channel_row(invite.channel_id)
        if channel is None or channel.channel_type in _INVITELESS_TYPES:
            raise WsCommandError("not_found", "Invite not found.", error_code="not_found")

        if len(invite.allowed_company_ids) > 0:
            user_company_ids = set(user.companies.keys())
            if len(user_company_ids & set(invite.allowed_company_ids)) == 0:
                raise WsCommandError(
                    "forbidden",
                    "This invite is restricted to specific companies.",
                    error_code="forbidden",
                )

        already = await self._channel_access.can_view(channel.channel_id, user_id=user.user_id)
        if already:
            return ChannelInviteJoinResult(channel_id=channel.channel_id)

        # fail-closed: строка участника, затем FGA tuple; при сбое tuple — компенсация строки
        await SyncChannelMember.ensure_member(
            channel.channel_id, user.user_id, company_id=channel.company_id
        )
        try:
            await self._channel_access.set_member(
                channel.channel_id, user_id=user.user_id, relation="member"
            )
        except Exception:
            _ = await SyncChannelMember.delete_by_user(channel.channel_id, user.user_id)
            raise
        recipients = await self._channel_access.list_member_user_ids(channel.channel_id)
        await publish_events(
            [
                event_channel_member_added(
                    channel.channel_id,
                    user.user_id,
                    company_id=channel.company_id,
                    recipient_user_ids=recipients,
                ),
            ]
        )
        return ChannelInviteJoinResult(channel_id=channel.channel_id)

    async def _require_grant_admin(self, channel_id: str, user_id: str) -> SyncChannel:
        scope = await require_channel_scope(channel_id, user_id=user_id, authz=self._authz)
        channel = scope.channel
        obj = (
            AuthzObject.company(channel.company_id)
            if channel.channel_type == "support"
            else AuthzObject.sync_channel(channel_id)
        )
        await self._authz.require_can_admin(obj, user_id=user_id)
        return channel

    async def list_grants(self, *, channel_id: str, user_id: str) -> ChannelCompanyGrantsRead:
        channel = await self._require_grant_admin(channel_id, user_id)
        company_ids = await SyncChannelCompanyGrant.list_company_ids_for_channel_asc(
            channel.channel_id
        )
        return ChannelCompanyGrantsRead(
            channel_id=channel.channel_id,
            company_ids=company_ids,
            subdomains=await self._subdomains_for(company_ids),
        )

    async def update_grants(
        self,
        *,
        channel_id: str,
        body: ChannelCompanyGrantsUpdate,
        user_id: str,
    ) -> ChannelCompanyGrantsRead:
        channel = await self._require_grant_admin(channel_id, user_id)
        _guard_grants_editable(channel)
        desired_ids, _sub = await self._resolve_subdomains(body.subdomains)
        desired = set(desired_ids) - {channel.company_id}
        current = set(
            await SyncChannelCompanyGrant.list_company_ids_for_channel_asc(channel.channel_id)
        )
        for company_id in sorted(desired - current):
            await SyncChannelCompanyGrant.ensure_grant(
                channel.channel_id, company_id, created_by_user_id=user_id
            )
            try:
                await self._channel_access.set_company_grant(
                    channel.channel_id, company_id=company_id
                )
            except Exception:
                _ = await SyncChannelCompanyGrant.delete_grant(
                    channel.channel_id, company_id=company_id
                )
                raise
        for company_id in sorted(current - desired):
            await self._channel_access.remove_company_grant(
                channel.channel_id, company_id=company_id
            )
            _ = await SyncChannelCompanyGrant.delete_grant(
                channel.channel_id, company_id=company_id
            )
        return ChannelCompanyGrantsRead(
            channel_id=channel.channel_id,
            company_ids=sorted(desired),
            subdomains=await self._subdomains_for(sorted(desired)),
        )
