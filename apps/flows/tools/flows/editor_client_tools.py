"""Client tools браузерного редактора flow: навигация и чтение выделения поверх канонического
ClientToolsInterrupt. Исполняет их вкладка браузера с открытым редактором — никакого нового
control protocol. Если ход не из клиента с редактором (metadata.client_tools не содержит имя
инструмента), волна не паркуется бессмысленно: LLM получает явный [error]-ответ и может
предложить пользователю открыть редактор. Набор — read/inspect и safe navigation, destructive
write исключён (W1.8).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from pydantic import BaseModel, ConfigDict, Field

from apps.flows.src.tools.client_tool_park import raise_client_tool_interrupt
from apps.flows.src.tools.decorator import tool
from core.types import JsonObject

if TYPE_CHECKING:
    from apps.flows.src.state import ExecutionState

FLOWS_EDITOR_TAG = "flows_editor"

EDITOR_CLIENT_TOOLS_QUESTION = "Выполняю действие в редакторе flow…"


def _require_editor_surface(tool_name: str, state: ExecutionState) -> str | None:
    """Явный отказ вместо бессмысленной парковки, если клиент хода не умеет исполнять editor tool.

    None — поверхность заявлена, инструмент паркует волну; строка — текст [error] для LLM
    канонической формы client_tool_result_content.
    """
    if tool_name in state.client_tool_names:
        return None
    return (
        f"[error] {tool_name}: flows editor is not open in this client. "
        "Ask the user to open the flow editor in the browser and try again."
    )


class FlowsEditorGetSelectionArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class FlowsEditorNodeTargetArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    node_id: str = Field(
        ...,
        min_length=1,
        description="ID ноды в открытом редакторе. Не выдумывай — бери из контекста экрана или flows_list_nodes.",
    )


@tool(
    name="flows_editor_get_selection",
    description=(
        "Читает живое выделение браузерного редактора flow: открытые flow_id/branch, выбранные "
        "ноды (включая мультивыделение) и флаг несохранённых изменений. Работает только когда "
        "у пользователя открыт редактор в браузере — иначе вернёт ошибку, предложи открыть редактор."
    ),
    tags=[FLOWS_EDITOR_TAG],
    parameters_model=FlowsEditorGetSelectionArgs,
)
async def flows_editor_get_selection(
    *,
    state: ExecutionState,
) -> str:
    refused = _require_editor_surface("flows_editor_get_selection", state)
    if refused is not None:
        return refused
    raise_client_tool_interrupt(
        "flows_editor_get_selection", {}, question=EDITOR_CLIENT_TOOLS_QUESTION
    )


@tool(
    name="flows_editor_focus_node",
    description=(
        "Выбирает ноду в открытом редакторе flow и центрирует канвас на ней — пользователь видит, "
        "о чём речь. Работает только когда у пользователя открыт редактор в браузере."
    ),
    tags=[FLOWS_EDITOR_TAG],
    parameters_model=FlowsEditorNodeTargetArgs,
)
async def flows_editor_focus_node(
    node_id: str,
    *,
    state: ExecutionState,
) -> str:
    arguments: JsonObject = {"node_id": node_id}
    refused = _require_editor_surface("flows_editor_focus_node", state)
    if refused is not None:
        return refused
    raise_client_tool_interrupt(
        "flows_editor_focus_node", arguments, question=EDITOR_CLIENT_TOOLS_QUESTION
    )


@tool(
    name="flows_editor_highlight_dataflow",
    description=(
        "Подсвечивает входящие и исходящие dataflow-связи ноды в открытом редакторе — полезно, "
        "когда объясняешь пользователю, как данные текут через ноду. Требует открытый редактор."
    ),
    tags=[FLOWS_EDITOR_TAG],
    parameters_model=FlowsEditorNodeTargetArgs,
)
async def flows_editor_highlight_dataflow(
    node_id: str,
    *,
    state: ExecutionState,
) -> str:
    arguments: JsonObject = {"node_id": node_id}
    refused = _require_editor_surface("flows_editor_highlight_dataflow", state)
    if refused is not None:
        return refused
    raise_client_tool_interrupt(
        "flows_editor_highlight_dataflow", arguments, question=EDITOR_CLIENT_TOOLS_QUESTION
    )


__all__ = [
    "EDITOR_CLIENT_TOOLS_QUESTION",
    "FLOWS_EDITOR_TAG",
    "flows_editor_focus_node",
    "flows_editor_get_selection",
    "flows_editor_highlight_dataflow",
]
