"""REST-зеркало каталога сессий: query/path → тот же `op_*`, что и WS."""

from typing import Annotated

from fastapi import APIRouter, Path, Query

from apps.flows.di import Di
from apps.flows.realtime.session_operations import (
    op_flows_sessions_change_project,
    op_flows_sessions_create_project,
    op_flows_sessions_list,
    op_flows_sessions_remove,
    op_flows_sessions_start_project_chat,
    op_flows_sessions_workspace,
)
from apps.flows.src.models.chat_workspace import (
    ChangeChatProjectPayload,
    ChatContext,
    ChatProjectInfo,
    ChatWorkspace,
    ChatWorkspacePayload,
    CreateChatProjectPayload,
    StartProjectChatPayload,
)
from apps.flows.src.models.session_config import (
    SessionConfig,
    SessionDeletedResponse,
    SessionIdPayload,
    SessionListPayload,
)
from core.context import require_context
from core.pagination import OffsetPage
from core.utils.time import UTCInput

router = APIRouter(tags=["sessions"])


@router.get("/", response_model=OffsetPage[SessionConfig])
async def list_sessions(
    di: Di,
    user_id: Annotated[str | None, Query(description="Фильтр по пользователю")] = None,
    flow_id: Annotated[str | None, Query(description="Фильтр по flow")] = None,
    branch_id: Annotated[str | None, Query(description="Фильтр по ветке (branch_id)")] = None,
    date_from: Annotated[UTCInput | None, Query(description="Начало периода")] = None,
    date_to: Annotated[UTCInput | None, Query(description="Конец периода")] = None,
    limit: Annotated[int, Query(ge=1, le=200, description="Максимум записей")] = 50,
    offset: Annotated[int, Query(ge=0, description="Смещение")] = 0,
) -> OffsetPage[SessionConfig]:
    return await op_flows_sessions_list(
        SessionListPayload(
            user_id=user_id,
            flow_id=flow_id,
            branch_id=branch_id,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
            offset=offset,
        ),
        user=require_context().user,
        di=di,
    )


@router.delete("/{session_id}", response_model=SessionDeletedResponse)
async def delete_session(
    di: Di,
    session_id: Annotated[str, Path(description="ID сессии для удаления")],
) -> SessionDeletedResponse:
    return await op_flows_sessions_remove(
        SessionIdPayload(session_id=session_id),
        user=require_context().user,
        di=di,
    )


@router.post("/workspace", response_model=ChatWorkspace)
async def workspace(di: Di, payload: ChatWorkspacePayload) -> ChatWorkspace:
    return await op_flows_sessions_workspace(payload, user=require_context().user, di=di)


@router.post("/projects", response_model=ChatProjectInfo)
async def create_project(di: Di, payload: CreateChatProjectPayload) -> ChatProjectInfo:
    return await op_flows_sessions_create_project(payload, user=require_context().user, di=di)


@router.post("/projects/change", response_model=ChatProjectInfo)
async def change_project(di: Di, payload: ChangeChatProjectPayload) -> ChatProjectInfo:
    return await op_flows_sessions_change_project(payload, user=require_context().user, di=di)


@router.post("/project-chats", response_model=ChatContext)
async def start_project_chat(di: Di, payload: StartProjectChatPayload) -> ChatContext:
    return await op_flows_sessions_start_project_chat(payload, user=require_context().user, di=di)
