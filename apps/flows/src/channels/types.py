"""
Типы для каналов коммуникации.
"""

from dataclasses import dataclass

from a2a.types import Message
from pydantic import Field

from apps.flows.src.models.flow_dispatch import TurnCheck
from apps.flows.src.state import ExecutionState, ExecutionTaskState, InterruptData
from core.files.file_ref import FileRef
from core.models import StrictBaseModel
from core.models.flow_ui_share import FlowUIShareGrant
from core.types import JsonObject


class FlowTaskResult(StrictBaseModel):
    """Результат выполнения flow на границе channel -> task."""

    response: str
    task_state: ExecutionTaskState | None
    interrupt: InterruptData | None = None
    breakpoint_hit: str | None = Field(default=None, min_length=1)
    breakpoint_state: JsonObject | None = None


@dataclass(kw_only=True, slots=True)
class PreparedTaskParams:
    """Ход после маршрутизации с закреплённой проекцией для проверки интерфейса и приёма Task."""

    flow_id: str
    task_id: str
    context_id: str
    session_id: str
    content: str
    branch_id: str
    is_resume: bool
    files: list[FileRef]
    message: Message
    metadata: JsonObject | None
    state: ExecutionState | None
    handoff_parent: ExecutionState | None
    share_grant: FlowUIShareGrant | None = None
    takeover_work_item_id: str | None = None
    before_accept: TurnCheck | None = None
