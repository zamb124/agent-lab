"""
Типы для каналов коммуникации.
"""

from dataclasses import dataclass
from typing import TypeAlias

from a2a.types import Message
from pydantic import Field

from apps.flows.src.state import ExecutionTaskState, InterruptData
from core.a2a.client_tools import ClientToolResultItem
from core.files.file_ref import FileRef
from core.models import StrictBaseModel
from core.models.context_models import Context
from core.models.flow_ui_share import FlowUIShareGrant
from core.types import JsonObject
from core.ui_document.protocol import FlowUIActionMessage

ChannelRequestContext: TypeAlias = Context | JsonObject | None


@dataclass(frozen=True)
class FlowExecutionTarget:
    """Явный target для TaskIQ kick после channel routing."""

    flow_id: str
    session_id: str
    context_id: str
    branch_id: str
    is_resume: bool


class FlowTaskResult(StrictBaseModel):
    """Результат выполнения flow на границе channel -> task."""

    response: str
    task_state: ExecutionTaskState | None
    interrupt: InterruptData | None = None
    breakpoint_hit: str | None = Field(default=None, min_length=1)
    breakpoint_state: JsonObject | None = None


@dataclass(kw_only=True, slots=True)
class PreparedTaskParams:
    """Проверенные входные данные канала. Пользователь и контекст имеют разные ID."""

    task_id: str
    context_id: str
    session_id: str
    content: str
    branch_id: str
    is_resume: bool
    files_data: list[FileRef]
    message: Message | None
    metadata: JsonObject | None
    user_id: str
    ui_action: FlowUIActionMessage | None = None
    client_tool_results: list[ClientToolResultItem] | None = None
    share_grant: FlowUIShareGrant | None = None
    initiator_user_id: str | None = None
    is_takeover_user_reply: bool = False
    takeover_work_item_id: str | None = None
    is_handoff_user_reply: bool = False
    handoff_child_session_id: str | None = None
    handoff_child_flow_id: str | None = None
    handoff_child_branch_id: str | None = None

    def __post_init__(self) -> None:
        if not self.user_id.strip():
            raise ValueError("A flow requires a user_id")
