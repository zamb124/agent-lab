"""Personal chat catalogue transport, shared by REST and realtime."""

from typing import Literal

from pydantic import Field

from core.models import StrictBaseModel
from core.pagination import OffsetPage
from core.utils.time import Instant


class ChatProjectInfo(StrictBaseModel):
    project_id: str
    name: str
    revision: int = 1
    archived: bool = False


class CreateChatProjectPayload(StrictBaseModel):
    name: str = Field(min_length=1, max_length=100)


class ProjectChange(StrictBaseModel):
    project_id: str = Field(min_length=1)
    revision: int = Field(ge=1)


class RenameProject(ProjectChange, CreateChatProjectPayload):
    action: Literal["rename"]


class ArchiveProject(ProjectChange):
    action: Literal["archive", "restore"]


class MoveChat(ProjectChange):
    action: Literal["move"]
    flow_id: str = Field(min_length=1)
    context_id: str = Field(min_length=1)
    previous_project_id: str | None


class ChangeChatProjectPayload(StrictBaseModel):
    change: RenameProject | ArchiveProject | MoveChat = Field(discriminator="action")


class ProjectFilter(StrictBaseModel):
    project_id: str | None


class StartProjectChatPayload(StrictBaseModel):
    project_id: str = Field(min_length=1)
    flow_id: str = Field(min_length=1)


class ChatContext(StrictBaseModel):
    context_id: str


class ChatWorkspacePayload(StrictBaseModel):
    browse: ProjectFilter | None = None
    flow_id: str = Field(min_length=1)
    branch_id: str = "default"
    context_id: str = Field(min_length=1)
    q: str = Field(default="", max_length=256)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=30, ge=1, le=100)


class ChatSessionRow(StrictBaseModel):
    session_id: str
    context_id: str
    flow_id: str
    flow_name: str
    branch_id: str
    user_id: str
    project_id: str | None
    first_message: str | None
    last_activity: Instant
    snippet: str | None
    match_task_id: str | None


class ChatWorkspace(StrictBaseModel):
    projects: list[ChatProjectInfo]
    active_project_id: str | None
    sessions: OffsetPage[ChatSessionRow]
