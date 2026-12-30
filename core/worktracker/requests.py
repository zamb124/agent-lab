"""Request/response модели API ядра задач WorkItem."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from core.files.file_ref import FileRef
from core.models import StrictBaseModel
from core.utils.time import UTCInput
from core.variables.models import VariableMap
from core.worktracker.models import (
    BoardColumn,
    WorkActor,
    WorkItemAssignment,
    WorkItemComment,
    WorkItemKind,
    WorkItemLink,
    WorkItemPriority,
    WorkItemState,
    WorkQueueMember,
    WorktrackerModel,
)
from core.worktracker.models.response import ResponseFilter, ResponsePolicy


class WorkItemListRequest(WorktrackerModel):
    before_work_item_id: str | None = Field(default=None, min_length=1, max_length=64)
    work_item_id: str | None = Field(default=None, min_length=1, max_length=64)
    board_id: str | None = None
    namespace: str | None = None
    kind: WorkItemKind | None = None
    state: WorkItemState | None = None
    work_queue_id: str | None = None
    created_by_me: bool = False
    assignee_user_id: str | None = None
    assignee_flow_id: str | None = None
    exclude_terminal: bool = False
    queue_unclaimed_only: bool = False
    response_filter: ResponseFilter | None = None
    work_queue_ids: list[str] | None = None
    limit: int = Field(default=200, ge=1, le=1000)
    offset: int = Field(default=0, ge=0)


class WorkItemCreateRequest(WorktrackerModel):
    title: str = Field(..., min_length=1)
    description: str = ""
    kind: WorkItemKind = WorkItemKind.GENERIC
    namespace: str | None = None
    board_id: str | None = None
    board_column_id: str | None = None
    priority: WorkItemPriority = WorkItemPriority.NORMAL
    due_date: UTCInput | None = None
    labels: list[str] = Field(default_factory=list)
    assignment: WorkItemAssignment | None = None
    blocking: bool = False
    links: list[WorkItemLink] = Field(default_factory=list)
    variables: VariableMap = Field(default_factory=dict)
    attachments: list[FileRef] = Field(default_factory=list)


class WorkItemUpdateRequest(WorktrackerModel):
    title: str | None = None
    description: str | None = None
    priority: WorkItemPriority | None = None
    due_date: UTCInput | None = None
    labels: list[str] | None = None
    links: list[WorkItemLink] | None = None
    variables: VariableMap | None = None
    attachments: list[FileRef] | None = None


class WorkItemAssignRequest(StrictBaseModel):
    assignment: WorkItemAssignment


class WorkItemMoveRequest(WorktrackerModel):
    board_column_id: str | None = None
    state: WorkItemState | None = None


class WorkItemCommentRequest(StrictBaseModel):
    text: str = ""
    files: list[FileRef] = Field(default_factory=list)


class WorkItemCancelRequest(WorktrackerModel):
    expected_activity_at: UTCInput | None = None


class WorkItemCompleteRequest(WorkItemCancelRequest):
    resolution_id: str | None = Field(default=None, min_length=1, max_length=64)
    resolution_text: str = ""
    resolution_files: list[FileRef] = Field(default_factory=list)
    terminal_state: WorkItemState = WorkItemState.DONE


class WorkQueueCreateRequest(StrictBaseModel):
    name: str = Field(..., min_length=1)
    slug: str = Field(..., min_length=1)
    description: str | None = None


class WorkQueueUpdateRequest(StrictBaseModel):
    response_policy: ResponsePolicy | None = None
    name: str | None = None
    description: str | None = None


class WorkQueueMemberAddRequest(StrictBaseModel):
    member: WorkActor
    role: Literal["owner", "member"] = "member"


class WorkQueueMemberRemoveRequest(StrictBaseModel):
    member: WorkActor


class BoardCreateRequest(StrictBaseModel):
    name: str = Field(..., min_length=1)
    namespace: str | None = None
    board_key: str = "generic"
    columns: list[BoardColumn] = Field(default_factory=list)


class BoardUpdateRequest(StrictBaseModel):
    name: str | None = None
    columns: list[BoardColumn] | None = None


class WorkItemCommentsList(StrictBaseModel):
    items: list[WorkItemComment]


class WorkQueueMembersList(StrictBaseModel):
    items: list[WorkQueueMember]
