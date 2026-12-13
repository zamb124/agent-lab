"""Personal projects. Context ownership is reserved before the first A2A send."""

from uuid import uuid4

from apps.flows.src.models.chat_project import ChatProject
from apps.flows.src.models.chat_project_session import ChatProjectSession
from apps.flows.src.models.chat_workspace import (
    ChatContext,
    ChatProjectInfo,
    ChatWorkspace,
    ChatWorkspacePayload,
    CreateChatProjectPayload,
    StartProjectChatPayload,
)
from apps.flows.src.services.flow_access_service import FlowAccessService
from core.errors.boundary import PlatformNotFoundError
from core.request_scope import CompanyScope


class ChatWorkspaceService:
    def __init__(self, flow_access_service: FlowAccessService) -> None:
        self._access: FlowAccessService = flow_access_service

    async def create_project(
        self, scope: CompanyScope, payload: CreateChatProjectPayload
    ) -> ChatProjectInfo:
        project = await ChatProject.create(scope.company_id, scope.user_id, payload.name)
        return ChatProjectInfo(project_id=project.project_id, name=project.name)

    async def start_project_chat(
        self, scope: CompanyScope, payload: StartProjectChatPayload
    ) -> ChatContext:
        if not await ChatProject.owned(scope.user_id, payload.project_id):
            raise PlatformNotFoundError("Project not found")
        context_id = str(uuid4())
        _ = await ChatProjectSession.create(
            scope.company_id, scope.user_id, payload.project_id, f"{payload.flow_id}:{context_id}"
        )
        return ChatContext(context_id=context_id)

    async def workspace(self, scope: CompanyScope, payload: ChatWorkspacePayload) -> ChatWorkspace:
        projects = await ChatProject.list_for_user_by_created_at_desc(scope.user_id)
        project_id = await ChatProjectSession.project_for_session(
            scope.company_id, scope.user_id, f"{payload.flow_id}:{payload.context_id}"
        )
        flow_ids = [payload.flow_id]
        if payload.q.strip() or project_id is not None:
            flow_ids = await self._access.filter_viewable_flow_ids(
                await ChatProjectSession.history_flow_ids(scope),
                company_id=scope.company_id,
                user_id=scope.user_id,
            )
        return ChatWorkspace(
            projects=[ChatProjectInfo(project_id=p.project_id, name=p.name) for p in projects],
            active_project_id=project_id,
            sessions=await ChatProjectSession.history_by_last_activity_desc(
                scope, payload, project_id, flow_ids
            ),
        )
