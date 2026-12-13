"""Personal chat catalogue transport, shared by REST and realtime."""

from datetime import datetime

from pydantic import Field, field_validator

from core.models import StrictBaseModel
from core.pagination import OffsetPage


class ChatProjectInfo(StrictBaseModel):
    project_id: str
    name: str


class CreateChatProjectPayload(StrictBaseModel):
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name", mode="before")
    @classmethod
    def trim_name(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class StartProjectChatPayload(StrictBaseModel):
    project_id: str = Field(min_length=1)
    flow_id: str = Field(min_length=1)


class ChatContext(StrictBaseModel):
    context_id: str


class ChatWorkspacePayload(StrictBaseModel):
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
    last_activity: datetime
    snippet: str | None
    match_task_id: str | None


class ChatWorkspace(StrictBaseModel):
    projects: list[ChatProjectInfo]
    active_project_id: str | None
    sessions: OffsetPage[ChatSessionRow]
