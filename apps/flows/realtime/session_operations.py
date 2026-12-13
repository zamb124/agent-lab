"""Каталог сессий: один `op_*` на verb для REST и WS RPC."""

from __future__ import annotations

from apps.flows.di import Di
from apps.flows.realtime.operations import (
    require_company_member,
    require_view_flow,
)
from apps.flows.src.models.chat_workspace import (
    ChangeChatProjectPayload,
    ChatContext,
    ChatProjectInfo,
    ChatWorkspace,
    ChatWorkspacePayload,
    CreateChatProjectPayload,
    MoveChat,
    StartProjectChatPayload,
)
from apps.flows.src.models.session_config import (
    SessionConfig,
    SessionDeletedResponse,
    SessionIdPayload,
    SessionListPayload,
)
from core.errors.boundary import PlatformNotFoundError
from core.models.identity_models import User
from core.pagination import OffsetPage
from core.websocket import (
    raise_conflict,
    raise_not_found,
)


async def op_flows_sessions_list(
    payload: SessionListPayload,
    *,
    user: User,
    di: Di,
) -> OffsetPage[SessionConfig]:
    _ = user
    _ = await require_company_member(di)
    return await di.workflow_runtime.search_sessions(
        user_id=payload.user_id,
        flow_id=payload.flow_id,
        branch_id=payload.branch_id,
        date_from=payload.date_from,
        date_to=payload.date_to,
        limit=payload.limit,
        offset=payload.offset,
    )


async def op_flows_sessions_remove(
    payload: SessionIdPayload,
    *,
    user: User,
    di: Di,
) -> SessionDeletedResponse:
    _ = user
    _ = await require_company_member(di)
    deleted = await di.workflow_runtime.delete_state(payload.session_id)
    if not deleted:
        raise_not_found(LookupError("Session not found"))
    return SessionDeletedResponse(success=True, session_id=payload.session_id)


async def op_flows_sessions_workspace(
    payload: ChatWorkspacePayload,
    *,
    user: User,
    di: Di,
) -> ChatWorkspace:
    _ = user
    scope = await require_company_member(di)
    _ = await require_view_flow(di, payload.flow_id)
    try:
        return await di.chat_workspace_service.workspace(scope, payload)
    except PlatformNotFoundError as exc:
        raise_not_found(exc)


async def op_flows_sessions_change_project(
    payload: ChangeChatProjectPayload, *, user: User, di: Di
) -> ChatProjectInfo:
    _ = user
    scope = await require_company_member(di)
    if isinstance(payload.change, MoveChat):
        _ = await require_view_flow(di, payload.change.flow_id)
    result = await di.chat_workspace_service.change_project(scope, payload)
    if result is None:
        raise_conflict(ValueError("Project changed or conversation in progress. Refresh and try again."))
    return result


async def op_flows_sessions_create_project(
    payload: CreateChatProjectPayload,
    *,
    user: User,
    di: Di,
) -> ChatProjectInfo:
    _ = user
    scope = await require_company_member(di)
    return await di.chat_workspace_service.create_project(scope, payload)


async def op_flows_sessions_start_project_chat(
    payload: StartProjectChatPayload,
    *,
    user: User,
    di: Di,
) -> ChatContext:
    _ = user
    scope = await require_company_member(di)
    _ = await require_view_flow(di, payload.flow_id)
    try:
        return await di.chat_workspace_service.start_project_chat(scope, payload)
    except PlatformNotFoundError as exc:
        raise_not_found(exc)
