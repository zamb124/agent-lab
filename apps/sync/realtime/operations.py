"""Единый реестр операций Sync — один handler, два транспорта.

Контракт:
    async def op_<entity>_<verb>(
        payload: <Op>Payload,
        *,
        user: User,
        di: Di,
    ) -> <Op>Result | None

Для каждой операции:
  - REST-route в `apps/sync/api/**` валидирует входное тело через Pydantic
    (FastAPI), вызывает `op_*` напрямую и сериализует результат.
  - WS command-handler (`core.websocket.register_service_operations`)
    валидирует payload через тот же Pydantic-класс и вызывает ту же `op_*`.

Zero-fallback canon (см. `main.mdc`):
  - Никаких `or default` / `getattr(payload, k, default)` — поля валидирует
    Pydantic, отсутствие = `ValidationError` → `WsCommandError("ws_invalid_payload", ...)`.
  - Никаких `try/except Exception` вокруг repository-вызовов. IO-ошибки
    идут наверх как 500.
  - Бизнес-инварианты: явный `raise WsCommandError(code, detail)`.
    Не «вернуть пустой результат».
  - `require_company` бросает, если контекста нет, — никаких неявных
    дефолтов на `system` или `user.active_company_id`.

Mutating-операции исполняются in-process. TaskIQ — только для явно
помеченных heavy-операций (`messages.transcribe_audio/video/call`):
`op_*` зовёт `SyncMessageService`, постановка в очередь — в сервисе.
"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from apps.sync.channel_read_helpers import channel_read_from_entity
from apps.sync.di import Di
from apps.sync.events import SupportChangedPayload, channel_requirement
from apps.sync.models.calls import (
    CallDeviceAction,
    CallLinkCreate,
    CallLinkInfo,
    CallLinkRead,
    CallRead,
    CallsAcceptPayload,
    CallScheduledLinkRead,
    CallsDeclinePayload,
    CallsEmployeeInvitePayload,
    CallsHangupPayload,
    CallsInvitePayload,
    CallsJoinAcceptPayload,
    CallsJoinInfoPayload,
    CallsLinksListPayload,
    CallsLinksRemovePayload,
    CallsLinksUpdatePayload,
    CallsMediaPayload,
    CallsTokenResult,
    JoinResponse,
)
from apps.sync.models.channel import SyncChannel
from apps.sync.models.channels import (
    ChannelCreate,
    ChannelMemberRead,
    ChannelMemberRole,
    ChannelRead,
    ChannelType,
    ChannelUpdate,
)
from apps.sync.models.company_members import CompanyMemberRead
from apps.sync.models.git import (
    GitResourceRefCreate,
    GitResourceRefRead,
)
from apps.sync.models.meetings import CallRecordingRead
from apps.sync.models.messages import (
    MessageAddress,
    MessageCreate,
    MessageEdit,
    MessageRead,
)
from apps.sync.models.thread_read import SupportPreviewsRead
from apps.sync.models.threads import (
    QuestionResults,
    QuestionScope,
    ThreadCreate,
    ThreadRead,
    ThreadRow,
)
from apps.sync.services.channel_invite_service import (
    ChannelCompanyGrantsRead,
    ChannelCompanyGrantsUpdate,
    ChannelInviteJoinResult,
    ChannelInvitePreview,
    ChannelInviteRead,
    ChannelInviteUpdate,
)
from core.authz.models import AuthzObject
from core.context.command import protect_command_reply
from core.files.file_ref import FileRef
from core.identity.flow_employee import is_flow_employee
from core.logging import get_logger
from core.models.identity_models import SYSTEM_COMPANY_ID, User
from core.pagination import CursorPage, ListResponse, OffsetPage
from core.request_scope import require_company
from core.websocket import raise_forbidden
from core.worktracker.events import operator_requirement
from core.worktracker.models import QueueAssignment

logger = get_logger(__name__)


# ---------------------------------------------------------------------------
# Кодирование cursor (общий формат для cursor списка messages через WS и REST)
# ---------------------------------------------------------------------------


# ===========================================================================
# Каналы
# ===========================================================================


class ChannelsListPayload(BaseModel):
    namespace: str | None = Field(default=None)
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class ChannelsUpdatePayload(BaseModel):
    channel_id: str = Field(min_length=1)
    body: ChannelUpdate


class ChannelReadPosition(BaseModel):
    thread_id: str | None = Field(default=None, min_length=1, max_length=64)
    through_message_id: str | None = Field(default=None, min_length=1, max_length=64)


class ChannelsMarkReadPayload(ChannelReadPosition):
    channel_id: str = Field(min_length=1)


class ChannelsTypingPayload(BaseModel):
    channel_id: str = Field(min_length=1)
    typing: bool
    thread_id: str | None = Field(default=None)


class ChannelsNotificationSettingsUpdatePayload(BaseModel):
    channel_id: str = Field(min_length=1)
    notifications_muted: bool


class ChannelsAddMemberPayload(BaseModel):
    channel_id: str = Field(min_length=1)
    user_id: str = Field(min_length=1)
    role: ChannelMemberRole = "member"


class ChannelsListMembersPayload(BaseModel):
    channel_id: str = Field(min_length=1)


async def op_channels_list(
    payload: ChannelsListPayload,
    *,
    user: User,
    di: Di,
) -> OffsetPage[ChannelRead]:
    company_id = require_company().company_id
    return await di.channel_service.list_channels(
        user_id=user.user_id,
        company_ids=list(user.companies.keys()),
        active_company_id=company_id,
        namespace=payload.namespace,
        limit=payload.limit,
        offset=payload.offset,
    )


async def op_channels_create(
    payload: ChannelCreate,
    *,
    user: User,
    di: Di,
) -> ChannelRead:
    company_id = require_company().company_id
    return await di.channel_service.create_channel(
        payload, actor_user_id=user.user_id, company_id=company_id
    )


async def op_channels_update(
    payload: ChannelsUpdatePayload,
    *,
    user: User,
    di: Di,
) -> ChannelRead:
    return await di.channel_service.update_channel(
        payload.channel_id,
        payload.body,
        actor_user_id=user.user_id,
    )


async def op_channels_mark_read(
    payload: ChannelsMarkReadPayload,
    *,
    user: User,
    di: Di,
) -> None:
    await di.channel_service.mark_read(
        channel_id=payload.channel_id, user_id=user.user_id, through_message_id=payload.through_message_id,
        thread_id=payload.thread_id,
    )
    return None


async def op_channels_typing(
    payload: ChannelsTypingPayload,
    *,
    user: User,
    di: Di,
) -> None:
    await di.channel_service.set_typing(
        channel_id=payload.channel_id,
        thread_id=payload.thread_id,
        typing=payload.typing,
        user_id=user.user_id,
    )
    return None


async def op_channels_notification_settings_update(
    payload: ChannelsNotificationSettingsUpdatePayload,
    *,
    user: User,
    di: Di,
) -> ChannelRead:
    return await di.channel_service.update_notification_settings(
        channel_id=payload.channel_id,
        notifications_muted=payload.notifications_muted,
        user_id=user.user_id,
    )


async def op_channels_add_member(
    payload: ChannelsAddMemberPayload,
    *,
    user: User,
    di: Di,
) -> ChannelMemberRead:
    return await di.channel_service.add_member(
        channel_id=payload.channel_id,
        member_user_id=payload.user_id,
        role=payload.role,
        actor_user_id=user.user_id,
    )


async def op_channels_list_members(
    payload: ChannelsListMembersPayload,
    *,
    user: User,
    di: Di,
) -> ListResponse[ChannelMemberRead]:
    return await di.channel_service.list_members(
        channel_id=payload.channel_id, user_id=user.user_id
    )


# ===========================================================================
# Треды
# ===========================================================================


class ThreadsListPayload(BaseModel):
    channel_id: str = Field(min_length=1)
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class ThreadsItemPayload(BaseModel):
    thread_id: str = Field(min_length=1)


class ThreadsCreatePayload(BaseModel):
    body: ThreadCreate


async def op_threads_list(
    payload: ThreadsListPayload,
    *,
    user: User,
    di: Di,
) -> OffsetPage[ThreadRow]:
    return await di.thread_service.list_threads(
        user_id=user.user_id,
        channel_id=payload.channel_id,
        limit=payload.limit,
        offset=payload.offset,
    )


async def op_threads_item(
    payload: ThreadsItemPayload,
    *,
    user: User,
    di: Di,
) -> ThreadRow:
    _ = require_company()
    return await di.thread_service.get_thread(payload.thread_id, user_id=user.user_id)


async def op_threads_create(
    payload: ThreadsCreatePayload,
    *,
    user: User,
    di: Di,
) -> ThreadRead:
    if payload.body.register_question and require_company().company_id != SYSTEM_COMPANY_ID:
        raise_forbidden(PermissionError("Support operators only"))
    thread = await di.thread_service.create_thread(payload.body, actor_user_id=user.user_id)
    if payload.body.register_question:
        await di.support_registration.process(thread.thread_id)
    return thread


# ===========================================================================
# Сообщения
# ===========================================================================


class MessagesListPayload(BaseModel):
    channel_id: str = Field(min_length=1)
    limit: int = Field(default=50, ge=1, le=200)
    before: str | None = Field(default=None)
    after: str | None = Field(default=None)


class MessagesSendPayload(BaseModel):
    channel_id: str = Field(min_length=1)
    body: MessageCreate


class MessagesEditPayload(BaseModel):
    channel_id: str = Field(min_length=1)
    message_id: str = Field(min_length=1)
    body: MessageEdit


class MessageIdPayload(BaseModel):
    channel_id: str = Field(min_length=1)
    message_id: str = Field(min_length=1)


class MessagesForwardPayload(BaseModel):
    local_id: str | None = Field(default=None, min_length=1, max_length=128)
    from_channel_id: str = Field(min_length=1)
    message_id: str = Field(min_length=1)
    to_channel_id: str = Field(min_length=1)
    thread_id: str | None = Field(default=None)


class MessagesReactPayload(BaseModel):
    channel_id: str = Field(min_length=1)
    message_id: str = Field(min_length=1)
    emoji: str | None = Field(default=None)


class MessagesPinPayload(BaseModel):
    channel_id: str = Field(min_length=1)
    message_id: str = Field(min_length=1)
    action: Literal["add", "remove"]


class MessagesMarkReadPayload(BaseModel):
    channel_id: str = Field(min_length=1)
    message_id: str = Field(min_length=1)


class MessagesTranscribeAudioPayload(BaseModel):
    channel_id: str = Field(min_length=1)
    message_id: str = Field(min_length=1)


class MessagesTranscribeVideoPayload(BaseModel):
    channel_id: str = Field(min_length=1)
    message_id: str = Field(min_length=1)


class MessagesTranscribeCallPayload(BaseModel):
    channel_id: str = Field(min_length=1)
    call_id: str = Field(min_length=1)


class MessagesTranscribeCallResult(BaseModel):
    status: Literal["queued"] = "queued"


async def op_messages_list(
    payload: MessagesListPayload,
    *,
    user: User,
    di: Di,
) -> CursorPage[MessageRead]:
    return await di.message_service.list_messages(
        user_id=user.user_id,
        channel_id=payload.channel_id,
        limit=payload.limit,
        before=payload.before,
        after=payload.after,
        for_operator=require_company().company_id == SYSTEM_COMPANY_ID,
    )


async def op_messages_locate(payload: MessageIdPayload, *, user: User, di: Di) -> MessageAddress:
    return await di.message_service.locate(
        user_id=user.user_id, channel_id=payload.channel_id, message_id=payload.message_id,
    )


class MessagesListThreadPayload(BaseModel):
    channel_id: str = Field(min_length=1)
    thread_id: str = Field(min_length=1)
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


async def op_messages_list_thread(
    payload: MessagesListThreadPayload,
    *,
    user: User,
    di: Di,
) -> OffsetPage[MessageRead]:
    return await di.message_service.list_thread(
        user_id=user.user_id,
        channel_id=payload.channel_id,
        thread_id=payload.thread_id,
        limit=payload.limit,
        offset=payload.offset,
    )


async def op_messages_send(
    payload: MessagesSendPayload,
    *,
    user: User,
    di: Di,
) -> MessageRead:
    return await di.message_service.send(
        active_company_id=require_company().company_id,
        user=user,
        channel_id=payload.channel_id,
        body=payload.body,
    )


async def op_messages_mark_read(
    payload: MessagesMarkReadPayload,
    *,
    user: User,
    di: Di,
) -> None:
    await di.message_service.mark_read(
        user_id=user.user_id,
        channel_id=payload.channel_id,
        message_id=payload.message_id,
    )
    return None


async def op_messages_edit(
    payload: MessagesEditPayload,
    *,
    user: User,
    di: Di,
) -> MessageRead:
    return await di.message_service.edit_message(
        user_id=user.user_id,
        channel_id=payload.channel_id,
        message_id=payload.message_id,
        contents=payload.body.contents,
    )


async def op_messages_delete(
    payload: MessageIdPayload,
    *,
    user: User,
    di: Di,
) -> MessageIdPayload:
    await di.message_service.delete_message(
        user_id=user.user_id,
        channel_id=payload.channel_id,
        message_id=payload.message_id,
    )
    return payload


async def op_messages_forward(
    payload: MessagesForwardPayload,
    *,
    user: User,
    di: Di,
) -> MessageRead:
    return await di.message_service.forward_message(
        active_company_id=require_company().company_id,
        user=user,
        from_channel_id=payload.from_channel_id,
        message_id=payload.message_id,
        to_channel_id=payload.to_channel_id,
        local_id=payload.local_id,
        thread_id=payload.thread_id,
    )


async def op_messages_react(
    payload: MessagesReactPayload,
    *,
    user: User,
    di: Di,
) -> MessageRead:
    return await di.message_service.react(
        user_id=user.user_id,
        channel_id=payload.channel_id,
        message_id=payload.message_id,
        emoji=payload.emoji,
    )


async def op_messages_pin(
    payload: MessagesPinPayload,
    *,
    user: User,
    di: Di,
) -> ChannelRead:
    return await di.message_service.pin(
        user_id=user.user_id,
        channel_id=payload.channel_id,
        message_id=payload.message_id,
        action=payload.action,
    )


async def op_messages_transcribe_audio(
    payload: MessagesTranscribeAudioPayload,
    *,
    user: User,
    di: Di,
) -> MessageRead:
    return await di.message_service.transcribe_audio(
        user_id=user.user_id,
        channel_id=payload.channel_id,
        message_id=payload.message_id,
    )


async def op_messages_transcribe_video(
    payload: MessagesTranscribeVideoPayload,
    *,
    user: User,
    di: Di,
) -> MessageRead:
    return await di.message_service.transcribe_video(
        user_id=user.user_id,
        channel_id=payload.channel_id,
        message_id=payload.message_id,
    )


async def op_messages_transcribe_call(
    payload: MessagesTranscribeCallPayload,
    *,
    user: User,
    di: Di,
) -> MessagesTranscribeCallResult:
    await di.message_service.transcribe_call(
        user_id=user.user_id,
        channel_id=payload.channel_id,
        call_id=payload.call_id,
    )
    return MessagesTranscribeCallResult(status="queued")


# ===========================================================================
# Git-ресурсы
# ===========================================================================


class GitResourcesUpsertPayload(BaseModel):
    body: GitResourceRefCreate


class GitResourcesGetPayload(BaseModel):
    git_ref_id: str = Field(min_length=1)


async def op_git_resources_upsert(
    payload: GitResourcesUpsertPayload,
    *,
    user: User,
    di: Di,
) -> GitResourceRefRead:
    _ = user
    company_id = require_company().company_id
    return await di.git_service.upsert(payload.body, company_id=company_id)


async def op_git_resources_get(
    payload: GitResourcesGetPayload,
    *,
    user: User,
    di: Di,
) -> GitResourceRefRead:
    _ = user
    _ = require_company()
    return await di.git_service.get(payload.git_ref_id)


# ===========================================================================
# Звонки (изменяющие WS-команды)
# ===========================================================================


class CallsRecordingStartPayload(BaseModel):
    request_id: UUID | None = None
    call_id: str = Field(min_length=1)


class CallsRecordingStopPayload(BaseModel):
    call_id: str = Field(min_length=1)


class CallsAdminTransferPayload(BaseModel):
    call_id: str = Field(min_length=1)
    target_user_id: str = Field(min_length=1)


async def op_calls_invite(
    payload: CallsInvitePayload,
    *,
    user: User,
    di: Di,
) -> CallRead:
    return await di.call_service.invite(payload, user_id=user.user_id)


async def op_calls_accept(
    payload: CallsAcceptPayload,
    *,
    user: User,
    di: Di,
) -> CallRead:
    company_id = require_company().company_id
    return await di.call_service.accept(
        payload,
        user_id=user.user_id,
        company_id=company_id,
    )


async def op_calls_decline(
    payload: CallsDeclinePayload,
    *,
    user: User,
    di: Di,
) -> CallRead:
    company_id = require_company().company_id
    return await di.call_service.decline(
        payload,
        user_id=user.user_id,
        company_id=company_id,
    )


async def op_calls_hangup(
    payload: CallsHangupPayload,
    *,
    user: User,
    di: Di,
) -> CallRead:
    return await di.call_service.hangup(payload, user_id=user.user_id)


async def op_calls_recording_start(
    payload: CallsRecordingStartPayload,
    *,
    user: User,
    di: Di,
) -> CallRecordingRead:
    return await di.call_recording_service.start(
        request_id=payload.request_id,
        call_id=payload.call_id,
        user_id=user.user_id,
    )


async def op_calls_recording_stop(
    payload: CallsRecordingStopPayload,
    *,
    user: User,
    di: Di,
) -> CallRecordingRead:
    return await di.call_recording_service.stop(
        call_id=payload.call_id,
        user_id=user.user_id,
    )


async def op_calls_employee_invite(
    payload: CallsEmployeeInvitePayload, *, user: User, di: Di
) -> None:
    return await di.call_employee_service.admit(
        payload.call_id,
        require_company().company_id,
        user,
        payload.employee_user_id,
    )


async def op_calls_admin_transfer(
    payload: CallsAdminTransferPayload,
    *,
    user: User,
    di: Di,
) -> CallRead:
    company_id = require_company().company_id
    return await di.call_service.transfer_admin(
        call_id=payload.call_id,
        target_user_id=payload.target_user_id,
        user_id=user.user_id,
        company_id=company_id,
    )


async def op_calls_media(
    payload: CallsMediaPayload,
    *,
    user: User,
    di: Di,
) -> CallRead:
    return await di.call_service.media(payload, user_id=user.user_id)


# ===========================================================================
# Звонки (чтение + ссылки + join)
# ===========================================================================


class CallsGetPayload(BaseModel):
    call_id: str = Field(min_length=1)


class CallsRecordingsListPayload(BaseModel):
    call_id: str = Field(min_length=1)


# HTTP-only device credentials never enter the realtime event journal.
async def op_calls_token(payload: CallsGetPayload, *, user: User, di: Di) -> CallsTokenResult:
    return await di.call_service.token(call_id=payload.call_id, user=user)


async def op_calls_device(payload: CallDeviceAction, *, call_id: str, di: Di) -> None:
    await di.call_service.device_action(call_id, payload)


async def op_calls_get(
    payload: CallsGetPayload,
    *,
    user: User,
    di: Di,
) -> CallRead:
    return await di.call_service.get_call(call_id=payload.call_id, user_id=user.user_id)


async def op_calls_recordings_list(
    payload: CallsRecordingsListPayload,
    *,
    user: User,
    di: Di,
) -> ListResponse[CallRecordingRead]:
    return await di.call_service.list_recordings(
        call_id=payload.call_id,
        user_id=user.user_id,
    )


async def op_calls_links_list(
    payload: CallsLinksListPayload,
    *,
    user: User,
    di: Di,
) -> OffsetPage[CallScheduledLinkRead] | OffsetPage[str]:
    company_id = require_company().company_id
    return await di.call_link_service.list_links(payload, user=user, company_id=company_id)


async def op_calls_links_create(
    body: CallLinkCreate,
    *,
    user: User,
    di: Di,
) -> CallLinkRead:
    company_id = require_company().company_id
    return await di.call_link_service.create_link(body, user=user, company_id=company_id)


async def op_calls_links_update(
    payload: CallsLinksUpdatePayload,
    *,
    user: User,
    di: Di,
) -> CallLinkRead:
    company_id = require_company().company_id
    return await di.call_link_service.update_link(payload, user=user, company_id=company_id)


async def op_calls_links_remove(
    payload: CallsLinksRemovePayload,
    *,
    user: User,
    di: Di,
) -> None:
    await di.call_link_service.remove_link(payload, user=user)
    return None


async def op_calls_join_info(
    payload: CallsJoinInfoPayload,
    *,
    user: User,
    di: Di,
) -> CallLinkInfo:
    _ = user
    return await di.call_link_service.join_info(payload)


async def op_calls_join_accept(
    payload: CallsJoinAcceptPayload,
    *,
    user: User,
    di: Di,
) -> JoinResponse:
    return await di.call_link_service.join_accept(payload, user=user)


# ===========================================================================
# Участники компании + общие каналы
# ===========================================================================


class CompanyMembersListPayload(BaseModel):
    limit: int = Field(default=200, ge=1, le=1000)
    offset: int = Field(default=0, ge=0)


class CompanySharedChannelsListPayload(BaseModel):
    peer_user_id: str = Field(min_length=1)
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


async def op_company_members_list(
    payload: CompanyMembersListPayload,
    *,
    user: User,
    di: Di,
) -> OffsetPage[CompanyMemberRead]:
    company_id = require_company().company_id
    return await di.channel_service.list_company_members_by_name_asc(
        company_id=company_id,
        user_id=user.user_id,
        limit=payload.limit,
        offset=payload.offset,
    )


async def op_company_shared_channels_list(
    payload: CompanySharedChannelsListPayload,
    *,
    user: User,
    di: Di,
) -> OffsetPage[ChannelRead]:
    return await di.channel_service.list_shared_channels(
        user_id=user.user_id,
        peer_user_id=payload.peer_user_id,
        company_ids=list(user.companies.keys()),
        active_company_id=require_company().company_id,
        limit=payload.limit,
        offset=payload.offset,
    )


# ===========================================================================
# Файлы (метаданные после REST upload)
# ===========================================================================


class FilesUploadCompletedPayload(BaseModel):
    file_id: str = Field(min_length=1)


async def op_files_upload_completed(
    payload: FilesUploadCompletedPayload,
    *,
    user: User,
    di: Di,
) -> FileRef:
    """Подтверждение метаданных файла после chunked REST upload.

    Бинарный поток идёт через `POST /sync/api/v1/files/uploads*` (chunked),
    а через WS клиент шлёт этот фрейм с `file_id` и получает `FileRef`.
    """
    _ = user
    return await di.files_service.require_stored_file_ref(payload.file_id)


# ===========================================================================
# Ссылки-приглашения каналов и каскадные гранты компаний
# ===========================================================================


class ChannelInvitesGetPayload(BaseModel):
    channel_id: str = Field(min_length=1)


class ChannelInvitesUpdatePayload(BaseModel):
    channel_id: str = Field(min_length=1)
    body: ChannelInviteUpdate


class ChannelInvitesPreviewPayload(BaseModel):
    link_token: str = Field(min_length=1)


class ChannelInvitesJoinPayload(BaseModel):
    link_token: str = Field(min_length=1)


class ChannelCompanyGrantsListPayload(BaseModel):
    channel_id: str = Field(min_length=1)


class ChannelCompanyGrantsUpdatePayload(BaseModel):
    channel_id: str = Field(min_length=1)
    body: ChannelCompanyGrantsUpdate


async def op_channel_invites_get(
    payload: ChannelInvitesGetPayload,
    *,
    user: User,
    di: Di,
) -> ChannelInviteRead:
    return await di.channel_invite_service.get_settings(
        channel_id=payload.channel_id, user_id=user.user_id
    )


async def op_channel_invites_update(
    payload: ChannelInvitesUpdatePayload,
    *,
    user: User,
    di: Di,
) -> ChannelInviteRead:
    return await di.channel_invite_service.update_settings(
        channel_id=payload.channel_id, body=payload.body, user_id=user.user_id
    )


async def op_channel_invites_preview(
    payload: ChannelInvitesPreviewPayload,
    *,
    user: User,
    di: Di,
) -> ChannelInvitePreview:
    return await di.channel_invite_service.preview(
        link_token=payload.link_token, user_id=user.user_id
    )


async def op_channel_invites_join(
    payload: ChannelInvitesJoinPayload,
    *,
    user: User,
    di: Di,
) -> ChannelInviteJoinResult:
    return await di.channel_invite_service.join(link_token=payload.link_token, user=user)


async def op_channel_company_grants_list(
    payload: ChannelCompanyGrantsListPayload,
    *,
    user: User,
    di: Di,
) -> ChannelCompanyGrantsRead:
    return await di.channel_invite_service.list_grants(
        channel_id=payload.channel_id, user_id=user.user_id
    )


async def op_channel_company_grants_update(
    payload: ChannelCompanyGrantsUpdatePayload,
    *,
    user: User,
    di: Di,
) -> ChannelCompanyGrantsRead:
    return await di.channel_invite_service.update_grants(
        channel_id=payload.channel_id, body=payload.body, user_id=user.user_id
    )


# ===========================================================================
# Поддержка: ленивый resolve support-канала активной компании
# ===========================================================================


class SupportSearchPayload(BaseModel):
    scope: QuestionScope
    text: str = Field(max_length=160)
    limit: int = Field(default=30, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


async def op_support_search(payload: SupportSearchPayload, *, user: User, di: Di) -> QuestionResults:
    return await di.channel_service.search_questions(
        scope=payload.scope, company_id=require_company().company_id,
        user_id=user.user_id, text=payload.text.strip(), limit=payload.limit, offset=payload.offset,
    )


class SupportConfirmPayload(BaseModel):
    thread_id: str = Field(min_length=1, max_length=64)
    after_message_id: str = Field(min_length=1, max_length=64)


async def op_support_confirm(payload: SupportConfirmPayload, *, user: User, di: Di) -> SupportChangedPayload:
    return await di.support_registration.confirm_solution(
        thread_id=payload.thread_id, after_message_id=payload.after_message_id,
        user_id=user.user_id, company_id=require_company().company_id,
    )


class SupportDeskPayload(BaseModel):
    thread_id: str = Field(min_length=1, max_length=64)


class SupportDeskRead(BaseModel):
    thread_id: str
    work_item_id: str | None = None
    claimed_by_user_id: str | None = None
    confirming: bool = False


async def op_support_desk(payload: SupportDeskPayload, *, user: User, di: Di) -> SupportDeskRead:
    if require_company().company_id != SYSTEM_COMPANY_ID:
        raise_forbidden(PermissionError("Open the operator desk in System"))
    item = await di.support_registration.operator_item(payload.thread_id, user.user_id)
    if not item or not isinstance(item.assignment, QueueAssignment):
        return SupportDeskRead(thread_id=payload.thread_id)
    protect_command_reply(operator_requirement(item.assignment.work_queue_id))
    return SupportDeskRead(
        thread_id=payload.thread_id, work_item_id=item.work_item_id,
        claimed_by_user_id=item.assignment.claimed_by_user_id, confirming=item.reply_intent is not None,
    )


class SupportPreviewsPayload(BaseModel):
    message_ids: list[str] = Field(min_length=1, max_length=100)


async def op_support_previews(payload: SupportPreviewsPayload, *, user: User, di: Di) -> SupportPreviewsRead:
    return await di.channel_service.support_previews(payload.message_ids, user_id=user.user_id)


class SupportResolvePayload(BaseModel):
    private: bool = False


async def op_support_resolve(
    payload: SupportResolvePayload,
    *,
    user: User,
    di: Di,
) -> ChannelRead:
    company_id = require_company().company_id
    await di.authz_service.require_can_view(AuthzObject.company(company_id), user_id=user.user_id)
    if is_flow_employee(user):
        raise_forbidden(PermissionError("Support requires a human account"))
    queue = await di.support_registration.ensure_queue() if payload.private else None
    channel = await di.support_channel_service.ensure_support_channel(
        company_id, created_by_user_id=user.user_id,
        private_queue_id=queue.work_queue_id if queue else None,
    )
    await di.authz_service.require_can_view(AuthzObject.sync_channel(channel.channel_id), user_id=user.user_id)
    protect_command_reply(channel_requirement(channel.channel_id))
    return await channel_read_from_entity(
        channel,
        viewer_user_id=user.user_id,
        channel_access=di.channel_access_service,
        resolve_user=True,
    )


# ===========================================================================
# Internal init компании (idle_worker company_init, signed context)
# ===========================================================================


class SyncCompanyInitPayload(BaseModel):
    company_id: str = Field(min_length=1)
    company_name: str = Field(min_length=1)


class SyncCompanyInitResponse(BaseModel):
    topic_channel_id: str
    support_channel_id: str


async def op_sync_company_init(
    payload: SyncCompanyInitPayload,
    *,
    user: User,
    di: Di,
) -> SyncCompanyInitResponse:
    """Дефолтный topic-канал + support-канал компании, идемпотентно.

    Зовётся idle-воркером `company_init_new_company` с internal context
    компании; рассинхрон `company_id` и активной компании — `forbidden`.
    """
    scope = require_company()
    if payload.company_id != scope.company_id:
        raise_forbidden(
            ValueError(
                f"company_id {payload.company_id!r} does not match active company {scope.company_id!r}"
            )
        )
    existing = (
        await SyncChannel.objects.filter(
            company_id=payload.company_id,
            namespace="default",
            channel_type=ChannelType.TOPIC.value,
        )
        .limit(1)
        .all()
    )
    if len(existing) >= 1:
        topic_channel_id = existing[0].channel_id
    else:
        created = await di.channel_service.create_channel(
            ChannelCreate(
                namespace="default",
                type=ChannelType.TOPIC,
                name=payload.company_name,
                is_private=False,
            ),
            actor_user_id=user.user_id,
            company_id=payload.company_id,
        )
        topic_channel_id = created.channel_id
    support = await di.support_channel_service.ensure_support_channel(
        payload.company_id, created_by_user_id=user.user_id
    )
    return SyncCompanyInitResponse(
        topic_channel_id=topic_channel_id,
        support_channel_id=support.channel_id,
    )
