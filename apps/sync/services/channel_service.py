"""Сценарии команд каналов Sync."""

from __future__ import annotations

import asyncio
from uuid import uuid4

from apps.sync.channel_read_helpers import (
    channel_read_from_entity,
)
from apps.sync.events import (
    channel_requirement,
    event_channel_created,
    event_channel_member_added,
    event_channel_notifications_updated,
    event_channel_read_updated,
    event_channel_typing,
    event_channel_updated,
)
from apps.sync.models.call import SyncCall
from apps.sync.models.call_participant import SyncCallParticipant
from apps.sync.models.channel import SyncChannel
from apps.sync.models.channel_member import SyncChannelMember
from apps.sync.models.channels import (
    ChannelCreate,
    ChannelMemberRead,
    ChannelMemberRole,
    ChannelRead,
    ChannelType,
    ChannelUpdate,
)
from apps.sync.models.company_members import CompanyMemberRead
from apps.sync.models.message import SyncMessage
from apps.sync.models.thread_read import SupportPreviewsRead, SyncThreadRead
from apps.sync.models.threads import QuestionResults, QuestionScope, SyncThread
from apps.sync.sender_display import user_brief
from apps.sync.services.channel_scope import require_channel_scope, require_unmanaged_channel
from apps.sync.services.support_history import is_support_operator
from apps.sync.services.sync_channel_access_service import SyncChannelAccessService
from apps.sync.ws_presence import SyncPresenceService
from core.authz.models import AuthzCheckItem, AuthzObject, AuthzSubject
from core.authz.service import AuthzService
from core.authz.types import AuthzRelation
from core.context.command import protect_command_reply
from core.events import publish_events
from core.identity.flow_employee import is_flow_employee
from core.logging import get_logger
from core.models.identity_models import SYSTEM_COMPANY_ID, Company, User
from core.namespace import NamespaceService
from core.pagination import ListResponse, OffsetPage
from core.utils.time import utcnow
from core.websocket import WsCommandError
from core.worktracker.events import operator_requirement
from core.worktracker.models import WorkQueue

logger = get_logger(__name__)


async def _update_channel_row(
    channel_id: str,
    body: ChannelUpdate,
    *,
    actor_user_id: str,
    authz: AuthzService,
    channel_access: SyncChannelAccessService,
) -> ChannelRead:
    data = body.model_dump(exclude_unset=True, exclude={"expected_name"})
    if not data:
        raise WsCommandError(
            "ws_invalid_payload",
            "No fields to update on the channel.",
            error_code="ws_invalid_payload",
        )
    scope = await require_channel_scope(
        channel_id, user_id=actor_user_id, authz=authz, relation="admin"
    )
    entity = scope.channel
    require_unmanaged_channel(entity.channel_type)
    saved = await SyncChannel.save_changed(entity, data, expected_name=body.expected_name)
    if saved is None:
        raise WsCommandError("conflict", "Channel name changed", error_code="conflict")
    result = await channel_read_from_entity(saved, viewer_user_id=actor_user_id, channel_access=channel_access)
    recipients = await channel_access.list_member_user_ids(channel_id)
    await publish_events([
        event_channel_updated(result, company_id=scope.tenant_company_id, recipient_user_ids=recipients),
    ])
    return result


async def _find_existing_direct_for_pair(
    *,
    user_a: str,
    user_b: str,
    namespace: str,
    channel_access: SyncChannelAccessService,
) -> SyncChannel | None:
    """Один личный чат с собеседником в рамках namespace (без дублей create)."""
    candidates = await SyncChannel.list_for_both_members_by_type_and_name_asc(
        user_a,
        user_b,
        limit=200,
        offset=0,
    )
    for ch in candidates:
        if ch.channel_type != ChannelType.DIRECT.value:
            continue
        if ch.namespace != namespace:
            continue
        member_ids = await channel_access.list_member_user_ids(ch.channel_id)
        if len(member_ids) == 2:
            return ch
    return None


async def _create_channel_row(
    body: ChannelCreate,
    *,
    actor_user_id: str,
    company_id: str,
    channel_access: SyncChannelAccessService,
    namespaces: NamespaceService,
) -> tuple[ChannelRead, bool]:
    """Создаёт канал, привязанный к платформенному `namespace`.

    Дефолты STT (`transcribe_voice_messages`, `speech_to_chat_enabled`)
    берутся из `Namespace.sync_settings`; на канале можно перекрыть точечно
    через `body.transcribe_voice_messages` / `body.speech_to_chat_enabled`.

    Возвращает (ChannelRead, created_new). Для direct с тем же собеседником
    и namespace возвращается существующий канал с created_new=False (без дублей).
    """
    require_unmanaged_channel(body.type.value)
    if body.type == ChannelType.DIRECT:
        mids = body.member_ids
        if mids is None or len(mids) != 1:
            raise ValueError("direct requires exactly one peer in member_ids.")
        if mids[0] == actor_user_id:
            raise ValueError("Cannot create a direct channel with yourself.")

    if body.type == ChannelType.CALENDAR_MEETING:
        if body.name is None or body.name.strip() == "":
            raise ValueError("calendar_meeting requires name (meeting title).")

    namespace = body.namespace if body.namespace else "default"
    ns_entity = await namespaces.ensure_exists(namespace)
    if ns_entity.company_id != company_id:
        raise PermissionError(f"Namespace '{namespace}' belongs to another company.")
    sync_defaults = ns_entity.sync_settings
    transcribe_voice = bool(sync_defaults.transcribe_voice_messages) if sync_defaults else False
    speech_to_chat = bool(sync_defaults.speech_to_chat_enabled) if sync_defaults else False
    if body.transcribe_voice_messages is not None:
        transcribe_voice = body.transcribe_voice_messages
    if body.speech_to_chat_enabled is not None:
        speech_to_chat = body.speech_to_chat_enabled

    if body.type == ChannelType.DIRECT:
        direct_member_ids = body.member_ids
        if direct_member_ids is None:
            raise ValueError("direct requires exactly one peer in member_ids.")
        peer_id = direct_member_ids[0]
        existing = await _find_existing_direct_for_pair(
            user_a=actor_user_id,
            user_b=peer_id,
            namespace=namespace,
            channel_access=channel_access,
        )
        if existing is not None:
            read = await channel_read_from_entity(
                existing,
                viewer_user_id=actor_user_id,
                channel_access=channel_access,
            )
            return read, False

    channel_id = uuid4().hex
    entity = SyncChannel(
        channel_id=channel_id,
        company_id=company_id,
        namespace=namespace,
        channel_type=body.type.value,
        name=body.name,
        is_private=body.is_private,
        created_at=utcnow(),
        created_by_user_id=actor_user_id,
        pinned_message_ids=[],
        transcribe_voice_messages=transcribe_voice,
        speech_to_chat_enabled=speech_to_chat,
    )
    _ = await SyncChannel.set(entity)
    member_ids = list(body.member_ids) if body.member_ids is not None else []
    await SyncChannelMember.ensure_member(channel_id, actor_user_id, company_id=company_id)
    for member_id in member_ids:
        await SyncChannelMember.ensure_member(channel_id, member_id, company_id=company_id)
    try:
        await channel_access.sync_channel_created(
            channel_id,
            company_id=company_id,
            owner_user_id=actor_user_id,
            member_user_ids=member_ids,
        )
    except Exception:
        _ = await SyncChannel.delete_by_id(channel_id)
        raise

    read = await channel_read_from_entity(
        entity,
        viewer_user_id=actor_user_id,
        channel_access=channel_access,
    )
    return read, True


class SyncChannelService:
    """Команды каналов: список, создание, участники, прочтение, typing."""

    def __init__(
        self,
        authz: AuthzService,
        channel_access: SyncChannelAccessService,
        namespaces: NamespaceService,
        presence: SyncPresenceService,
    ) -> None:
        self._authz: AuthzService = authz
        self._channel_access: SyncChannelAccessService = channel_access
        self._namespaces: NamespaceService = namespaces
        self._presence: SyncPresenceService = presence

    async def filter_visible(
        self,
        channels: list[SyncChannel],
        *,
        user_id: str,
        peer_user_id: str | None = None,
    ) -> list[SyncChannel]:
        """SQL-кандидаты пересекаются с FGA can_view."""
        # В одном пакете до 100 проверок. Общий список требует двух проверок на канал.
        chunk_size = 100 if peer_user_id is None else 50
        visible: list[SyncChannel] = []
        for start in range(0, len(channels), chunk_size):
            visible.extend(await self._visible_batch(channels[start:start + chunk_size], user_id, peer_user_id))
        return visible

    async def _visible_batch(
        self, channels: list[SyncChannel], user_id: str, peer_user_id: str | None,
    ) -> list[SyncChannel]:
        checks: list[AuthzCheckItem] = [
            AuthzCheckItem(
                subject=AuthzSubject.user(user_id),
                relation=AuthzRelation.CAN_VIEW,
                obj=AuthzObject.sync_channel(channel.channel_id),
                correlation_id=channel.channel_id,
            )
            for channel in channels
        ]
        if peer_user_id is not None:
            checks.extend(
                AuthzCheckItem(
                    subject=AuthzSubject.user(peer_user_id),
                    relation=AuthzRelation.CAN_VIEW,
                    obj=AuthzObject.sync_channel(channel.channel_id),
                    correlation_id=f"peer:{channel.channel_id}",
                )
                for channel in channels
            )
        allowed = await self._authz.batch_check(checks)
        if peer_user_id is None:
            return [channel for channel, ok in zip(channels, allowed, strict=True) if ok]
        viewer_flags = allowed[: len(channels)]
        peer_flags = allowed[len(channels) :]
        return [
            channel
            for channel, viewer_ok, peer_ok in zip(channels, viewer_flags, peer_flags, strict=True)
            if viewer_ok and peer_ok
        ]

    async def search_questions(
        self, *, scope: QuestionScope, company_id: str, user_id: str, text: str, limit: int, offset: int,
    ) -> QuestionResults:
        participant = user_id if scope == "mine" else None
        if scope == "desk":
            if company_id != SYSTEM_COMPANY_ID or not await is_support_operator(self._authz, user_id):
                raise WsCommandError("forbidden", "Operator access required", error_code="forbidden")
            protect_command_reply(operator_requirement(WorkQueue.SUPPORT_ID))
            candidates = await SyncChannel.support_channels()
        else:
            if not await self._channel_access.is_company_member(company_id, user_id):
                raise WsCommandError("forbidden", "Company membership required", error_code="forbidden")
            candidates = await SyncChannel.customer_support_channels(company_id, participant)
        channels = await self.filter_visible(candidates, user_id=user_id)
        owners = {c.channel_id: c.company_id for c in channels}
        matching: set[str] = set()
        if scope == "desk" and text:
            directory = await Company.directory_by_ids(sorted(set(owners.values())))
            term = text.casefold()
            companies = {
                company.company_id for company in directory.values()
                if term in company.name.casefold() or term in company.company_id.casefold()
                or (company.subdomain and term in f"@{company.subdomain}".casefold())
            }
            matching = {key for key, owner in owners.items() if owner in companies}
        page = await SyncThread.search_questions_by_created_at_and_thread_id_desc(
            text.removeprefix("#") if text.startswith("#") and len(text) > 1 else text,
            visible=owners, matching=matching, participant=participant,
            limit=limit, offset=offset,
        )
        protect_command_reply(*(channel_requirement(cid) for cid in sorted({m.channel_id for m in page.items})))
        titles = await SyncMessage.root_previews({m.root_message_id: m.channel_id for m in page.items})
        for result in page.items:
            result.preview = titles.get(result.root_message_id)
        return page

    async def support_previews(self, message_ids: list[str], *, user_id: str) -> SupportPreviewsRead:
        questions = await SyncThread.support_questions(message_ids)
        channels = await SyncChannel.support_by_ids({q.channel_id for q in questions.values()})
        visible = await self.filter_visible(channels, user_id=user_id)
        owners = {channel.channel_id: channel.company_id for channel in visible}
        allowed = {root: q for root, q in questions.items() if owners.get(q.channel_id) == q.company_id}
        protect_command_reply(*(channel_requirement(cid) for cid in owners))
        activity = await SyncThreadRead.activity_by_priority_desc_sent_at_asc(
            [q.thread_id for q in allowed.values()], user_id,
        )
        return SupportPreviewsRead(
            previews=await SyncMessage.root_previews({root: q.channel_id for root, q in allowed.items()}),
            activity={root: activity[q.thread_id] for root, q in allowed.items() if q.thread_id in activity},
        )

    async def list_channels(
        self,
        *,
        user_id: str,
        company_ids: list[str],
        active_company_id: str,
        namespace: str | None,
        limit: int,
        offset: int,
    ) -> OffsetPage[ChannelRead]:
        """Единый инбокс: все членства пользователя независимо от активной компании.

        ``company_ids`` — компании пользователя (для каскадных грантов);
        ``active_company_id`` — только для семантики фильтра namespace.
        """
        candidates = await SyncChannel.list_member_channels_unified_by_type_and_name_asc(
            user_id,
            company_ids=company_ids,
            active_company_id=active_company_id,
            namespace=namespace,
            limit=None,
            offset=0,
        )
        visible = await self.filter_visible(candidates, user_id=user_id)
        return await self._channel_page(visible, user_id=user_id, limit=limit, offset=offset)

    async def _channel_page(
        self, visible: list[SyncChannel], *, user_id: str, limit: int, offset: int,
    ) -> OffsetPage[ChannelRead]:
        channels = visible[offset:offset + limit]
        protect_command_reply(*(
            channel_requirement(row.channel_id) for row in channels if row.channel_type == ChannelType.SUPPORT.value
        ))
        channel_ids = [channel.channel_id for channel in channels]
        summaries = await SyncMessage.channel_lane_summaries_by_channel_id_asc_and_sent_at_desc(
            channel_ids=channel_ids,
            viewer_user_id=user_id,
        )
        requester_ids = sorted({c.support_requester_id for c in channels if c.support_requester_id})
        requesters = await User.get_many(requester_ids) if requester_ids else {}
        viewer_settings = await SyncChannelMember.viewer_settings(user_id, channel_ids)
        directory = await Company.directory_by_ids(sorted({c.company_id for c in channels}))
        sessions = await SyncCall.open_in_channels(channel_ids)
        invited = await SyncCallParticipant.invitations_for(user_id, [call.call_id for call in sessions])
        joinable = {call.channel_id: call.call_id for call in sessions if call.call_id in invited}
        items: list[ChannelRead] = []
        for channel in channels:
            read = await channel_read_from_entity(
                channel,
                viewer_user_id=user_id,
                channel_access=self._channel_access,
                resolve_user=True,
                lane_summary=summaries[channel.channel_id],
                directory=directory,
                requesters=requesters,
                viewer_settings=viewer_settings,
            )
            read.active_call_id = joinable.get(channel.channel_id)
            items.append(read)
        return OffsetPage[ChannelRead](items=items, total=len(visible), limit=limit, offset=offset)

    async def create_channel(
        self,
        body: ChannelCreate,
        *,
        actor_user_id: str,
        company_id: str,
    ) -> ChannelRead:
        channel, created_new = await _create_channel_row(
            body,
            actor_user_id=actor_user_id,
            company_id=company_id,
            channel_access=self._channel_access,
            namespaces=self._namespaces,
        )
        if created_new:
            recipients = await self._channel_access.list_member_user_ids(channel.channel_id)
            await publish_events(
                [
                    event_channel_created(
                        channel, company_id=company_id, recipient_user_ids=recipients
                    ),
                ]
            )
        return channel

    async def update_channel(
        self,
        channel_id: str,
        body: ChannelUpdate,
        *,
        actor_user_id: str,
    ) -> ChannelRead:
        return await _update_channel_row(
            channel_id,
            body,
            actor_user_id=actor_user_id,
            authz=self._authz,
            channel_access=self._channel_access,
        )

    async def mark_read(
        self, *, channel_id: str, user_id: str, through_message_id: str | None, thread_id: str | None = None,
    ) -> None:
        scope = await require_channel_scope(channel_id, user_id=user_id, authz=self._authz)
        if thread_id and not through_message_id:
            raise WsCommandError("not_found", "Thread position required", error_code="not_found")
        if through_message_id is None:
            rows = await SyncMessage.list_root_lane_by_sent_at_and_message_id_desc(channel_id, limit=1)
            message = rows[0] if rows else None
        else:
            message = await SyncMessage.by_message_id(through_message_id)
            if (message is None or message.channel_id != channel_id
                or message.company_id != scope.tenant_company_id or message.thread_id != thread_id
                or message.deleted_at is not None):
                raise WsCommandError("not_found", "Message not found.", error_code="not_found")
        if message is None:
            return
        if thread_id:
            if not await SyncThreadRead.advance(thread_id, user_id, message.message_id, message.sent_at):
                return
            recipients = [user_id]
        else:
            await SyncChannelMember.ensure_member(channel_id, user_id, company_id=scope.tenant_company_id)
            if not await SyncChannelMember.update_last_read_at(
                channel_id, user_id, message.sent_at, message_id=message.message_id,
            ):
                return
            recipients = await self._channel_access.list_member_user_ids(channel_id)
        await publish_events(
            [
                event_channel_read_updated(
                    channel_id,
                    user_id,
                    message.sent_at,
                    message_id=message.message_id,
                    thread_id=thread_id,
                    company_id=scope.tenant_company_id,
                    recipient_user_ids=recipients,
                ),
            ]
        )

    async def set_typing(
        self,
        *,
        channel_id: str,
        thread_id: str | None,
        typing: bool,
        user_id: str,
    ) -> None:
        scope = await require_channel_scope(channel_id, user_id=user_id, authz=self._authz)
        if thread_id is not None and thread_id != "":
            thread = await SyncThread.get(thread_id)
            if thread is None:
                raise WsCommandError(
                    "not_found", f"Thread {thread_id} not found.", error_code="not_found"
                )
            if thread.channel_id != channel_id:
                raise WsCommandError(
                    "forbidden",
                    "Thread does not belong to the given channel.",
                    error_code="forbidden",
                )
        user_obj = await User.get(user_id)
        if user_obj is None:
            raise WsCommandError("not_found", f"User {user_id} not found.", error_code="not_found")
        recipients = await self._channel_access.list_member_user_ids(channel_id)
        await publish_events(
            [
                event_channel_typing(
                    channel_id=channel_id,
                    thread_id=thread_id if thread_id else None,
                    typing=typing,
                    user=user_brief(user_obj),
                    company_id=scope.tenant_company_id,
                    recipient_user_ids=recipients,
                ),
            ]
        )

    async def update_notification_settings(
        self,
        *,
        channel_id: str,
        notifications_muted: bool,
        user_id: str,
    ) -> ChannelRead:
        scope = await require_channel_scope(channel_id, user_id=user_id, authz=self._authz)
        channel = scope.channel
        # Первый mute-toggle каскадного участника материализует member-строку.
        await SyncChannelMember.ensure_member(
            channel_id, user_id, company_id=scope.tenant_company_id
        )
        await SyncChannelMember.update_notifications_muted(channel_id, user_id, notifications_muted)
        await publish_events([
            event_channel_notifications_updated(
                channel_id, user_id=user_id, company_id=scope.tenant_company_id, notifications_muted=notifications_muted,
            ),
        ])
        summaries = await SyncMessage.channel_lane_summaries_by_channel_id_asc_and_sent_at_desc(
            channel_ids=[channel.channel_id],
            viewer_user_id=user_id,
        )
        return await channel_read_from_entity(
            channel,
            viewer_user_id=user_id,
            channel_access=self._channel_access,
            resolve_user=True,
            lane_summary=summaries[channel.channel_id],
        )

    async def add_member(
        self,
        *,
        channel_id: str,
        member_user_id: str,
        role: ChannelMemberRole,
        actor_user_id: str,
    ) -> ChannelMemberRead:
        scope = await require_channel_scope(
            channel_id, user_id=actor_user_id, authz=self._authz, relation="admin"
        )
        require_unmanaged_channel(scope.channel.channel_type)
        await SyncChannelMember.ensure_member(
            channel_id, member_user_id, company_id=scope.tenant_company_id
        )
        try:
            await self._channel_access.set_member(channel_id, user_id=member_user_id, relation=role)
        except Exception:
            _ = await SyncChannelMember.delete_by_user(channel_id, member_user_id)
            raise
        recipients = await self._channel_access.list_member_user_ids(channel_id)
        await publish_events(
            [
                event_channel_member_added(
                    channel_id,
                    member_user_id,
                    company_id=scope.tenant_company_id,
                    recipient_user_ids=recipients,
                ),
            ]
        )
        return ChannelMemberRead(user_id=member_user_id, role=role)

    async def list_members(
        self, *, channel_id: str, user_id: str
    ) -> ListResponse[ChannelMemberRead]:
        _scope = await require_channel_scope(channel_id, user_id=user_id, authz=self._authz)
        rows = await self._channel_access.list_member_rows_by_user_id_asc(channel_id)
        return ListResponse[ChannelMemberRead](
            items=[ChannelMemberRead(user_id=uid, role=member_role) for uid, member_role in rows]
        )

    async def list_company_members_by_name_asc(
        self,
        *,
        company_id: str,
        user_id: str,
        limit: int,
        offset: int,
    ) -> OffsetPage[CompanyMemberRead]:
        company = await Company.get(company_id)
        if company is None:
            raise WsCommandError("not_found", "Company not found.", error_code="not_found")
        all_member_uids = [uid for uid in company.members if uid != user_id]
        total = len(all_member_uids)
        member_uids = all_member_uids[offset : offset + limit]
        presence_map, users_by_id = await asyncio.gather(
            self._presence.peer_presence(member_uids),
            User.get_many(member_uids),
        )
        items: list[CompanyMemberRead] = []
        for uid in member_uids:
            roles_raw = company.members[uid]
            member_user = users_by_id.get(uid)
            if member_user is None:
                logger.warning(
                    "sync.company_member.user_missing",
                    member_uid=uid,
                )
                continue
            pr = presence_map[uid]
            items.append(
                CompanyMemberRead(
                    user_id=uid,
                    name=member_user.name,
                    roles=list(roles_raw),
                    avatar_url=member_user.avatar_url,
                    is_flow_employee=is_flow_employee(member_user),
                    is_online=pr.is_online,
                    last_seen_at=pr.last_seen_at,
                )
            )
        items.sort(key=lambda member: member.name.casefold())
        return OffsetPage[CompanyMemberRead](items=items, total=total, limit=limit, offset=offset)

    async def list_shared_channels(
        self,
        *,
        user_id: str,
        peer_user_id: str,
        company_ids: list[str],
        active_company_id: str,
        limit: int,
        offset: int,
    ) -> OffsetPage[ChannelRead]:
        """Общие каналы двух пользователей независимо от tenant.

        Утечки нет: кандидаты пересекаются FGA can_view обоих участников.
        """
        peer = await User.get(peer_user_id)
        if peer is None:
            raise WsCommandError("not_found", "User not found.", error_code="not_found")
        if peer_user_id == user_id:
            return await self.list_channels(
                user_id=user_id, company_ids=company_ids, active_company_id=active_company_id,
                namespace=None, limit=limit, offset=offset,
            )
        candidates = await SyncChannel.list_for_both_members_by_type_and_name_asc(
            user_id, peer_user_id, limit=None, offset=0,
        )
        visible = await self.filter_visible(candidates, user_id=user_id, peer_user_id=peer_user_id)
        return await self._channel_page(visible, user_id=user_id, limit=limit, offset=offset)
