"""Сценарии команд тредов Sync."""

from __future__ import annotations

from uuid import uuid4

from apps.sync.events import event_thread_created
from apps.sync.models.common import UserBrief
from apps.sync.models.message import SyncMessage
from apps.sync.models.threads import SyncThread, ThreadCreate, ThreadRead, ThreadRow
from apps.sync.realtime.handlers import channel_recipient_user_ids
from apps.sync.services.channel_scope import require_channel_scope
from apps.sync.services.support_history import eligible_support_authors
from apps.sync.services.sync_channel_access_service import SyncChannelAccessService
from core.authz.service import AuthzService
from core.events import publish_events
from core.models.identity_models import User
from core.pagination import OffsetPage
from core.utils.time import utcnow
from core.websocket import WsCommandError


async def _user_brief(user_id: str, *, resolve_user: bool) -> UserBrief:
    display_name = user_id
    avatar_url = None
    if resolve_user:
        user = await User.get(user_id)
        if user is not None:
            display_name = user.name
            avatar_url = user.avatar_url
    return UserBrief(user_id=user_id, display_name=display_name, avatar_url=avatar_url)


class SyncThreadService:
    """Список, чтение и создание треда."""

    def __init__(self, authz: AuthzService, channel_access: SyncChannelAccessService) -> None:
        self._authz: AuthzService = authz
        self._channel_access: SyncChannelAccessService = channel_access

    async def list_threads(
        self,
        *,
        user_id: str,
        channel_id: str,
        limit: int,
        offset: int,
    ) -> OffsetPage[ThreadRow]:
        _scope = await require_channel_scope(channel_id, user_id=user_id, authz=self._authz)
        threads = await SyncThread.list_in_channel_by_created_at_desc(
            channel_id,
            limit=limit,
            offset=offset,
        )
        items = [ThreadRow.model_validate(thread.model_dump()) for thread in threads]
        return OffsetPage[ThreadRow](items=items, total=await SyncThread.count_in_channel(channel_id), limit=limit, offset=offset)

    async def get_thread(self, thread_id: str, *, user_id: str) -> ThreadRow:
        thread = await SyncThread.get(thread_id)
        if thread is None:
            raise WsCommandError(
                "not_found",
                f"Thread {thread_id!r} not found.",
                error_code="not_found",
            )
        _ = await require_channel_scope(thread.channel_id, user_id=user_id, authz=self._authz)
        return ThreadRow.model_validate(thread.model_dump())

    async def create_thread(
        self,
        body: ThreadCreate,
        *,
        actor_user_id: str,
    ) -> ThreadRead:
        root = await SyncMessage.get(body.root_message_id)
        if root is None:
            raise ValueError("root_message_id not found.")
        scope = await require_channel_scope(
            root.channel_id, user_id=actor_user_id, authz=self._authz
        )
        company_id = scope.tenant_company_id
        if root.deleted_at is not None or root.company_id != company_id:
            raise ValueError("Invalid thread root")
        if body.register_question and (
            root.thread_id or root.call_id or not await eligible_support_authors(
                self._authz, scope, actor_user_id, {root.sender_user_id},
            )
        ):
            raise WsCommandError("forbidden", "Choose a customer message", error_code="forbidden")
        entity = SyncThread(
            thread_id=uuid4().hex,
            company_id=company_id,
            channel_id=root.channel_id,
            root_message_id=body.root_message_id,
            title=body.title,
            created_at=utcnow(),
            created_by_user_id=actor_user_id,
        )
        try:
            entity, created = await SyncThread.open_for_root(
                entity, author_id=root.sender_user_id, register=body.register_question,
            )
        except ValueError as exc:
            raise WsCommandError("conflict", str(exc), error_code="conflict") from exc
        thread = ThreadRead(
            thread_id=entity.thread_id,
            channel_id=entity.channel_id,
            root_message_id=entity.root_message_id,
            title=entity.title,
            created_at=entity.created_at,
            created_by=await _user_brief(entity.created_by_user_id, resolve_user=True),
        )
        if not created or body.register_question:
            return thread
        recipients = await channel_recipient_user_ids(self._channel_access, thread.channel_id)
        await publish_events(
            [
                event_thread_created(thread, company_id=company_id, recipient_user_ids=recipients),
            ]
        )
        return thread
