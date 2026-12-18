"""Client tools браузерного редактора flow: навигация и чтение выделения поверх канонического
ClientToolsInterrupt. Исполняет их вкладка браузера с открытым редактором — никакого нового
control protocol. Если ход не из клиента с редактором (metadata.client_tools не содержит имя
инструмента), волна не паркуется бессмысленно: LLM получает явный [error]-ответ и может
предложить пользователю открыть редактор. Изменения локального черновика возможны только после
подтверждения во вкладке редактора.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from apps.flows.src.tools.client_tool_park import raise_client_tool_interrupt
from apps.flows.src.tools.decorator import tool
from apps.flows.tools.flows.interface_changes import interface_changes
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


class _InterfaceTarget(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    flow_id: str = Field(min_length=1)
    branch_id: str = Field(min_length=1, description="target_branch_id редактора, включая base")


class _ReadInterface(_InterfaceTarget):
    page_id: str | None = Field(description="ID страницы или null для активной")
    block_types: list[str] = Field(
        max_length=10, description="Типы для справки по свойствам или []"
    )


class _ProposeInterface(_InterfaceTarget):
    revision: str = Field(min_length=1, description="revision из flows_editor_read_interface")
    changes_json: str = Field(
        min_length=2,
        max_length=100_000,
        description=(
            "JSON-массив команд по инструкции flows-editor. op: create_page, edit_page, "
            "remove_page, set_start_page, insert_block, replace_block, move_block, remove_block."
        ),
    )


@tool(
    name="flows_editor_read_interface",
    description=(
        "Читает локальный черновик интерфейса в открытом редакторе. Возвращает индекс страниц, "
        "одну страницу с блоками, выделение, revision и справку по запрошенным типам блоков."
    ),
    tags=[FLOWS_EDITOR_TAG],
    parameters_model=_ReadInterface,
)
async def flows_editor_read_interface(
    flow_id: str,
    branch_id: str,
    page_id: str | None,
    block_types: list[str],
    *,
    state: ExecutionState,
) -> str:
    name = "flows_editor_read_interface"
    if refused := _require_editor_surface(name, state):
        return refused
    raise_client_tool_interrupt(
        name,
        {
            "flow_id": flow_id,
            "branch_id": branch_id,
            "page_id": page_id,
            "block_types": list(block_types),
        },
        question=EDITOR_CLIENT_TOOLS_QUESTION,
    )


@tool(
    name="flows_editor_propose_interface",
    description=(
        "Предлагает пакет правок страниц и блоков по revision живого черновика. "
        "Редактор показывает изменения пользователю и применяет их одним отменяемым шагом "
        "только после подтверждения. Не сохраняет и не публикует flow."
    ),
    tags=[FLOWS_EDITOR_TAG],
    parameters_model=_ProposeInterface,
)
async def flows_editor_propose_interface(
    flow_id: str, branch_id: str, revision: str, changes_json: str, *, state: ExecutionState
) -> str:
    name = "flows_editor_propose_interface"
    if refused := _require_editor_surface(name, state):
        return refused
    try:
        changes = interface_changes(changes_json)
    except ValidationError as exc:
        return f"[error] Invalid interface changes: {exc.errors(include_input=False, include_url=False)[:5]}"
    raise_client_tool_interrupt(
        name,
        {
            "flow_id": flow_id,
            "branch_id": branch_id,
            "revision": revision,
            "changes": list(changes),
        },
        question="Подтвердите изменения черновика в редакторе интерфейса",
    )


__all__ = [
    "EDITOR_CLIENT_TOOLS_QUESTION",
    "FLOWS_EDITOR_TAG",
    "flows_editor_focus_node",
    "flows_editor_get_selection",
    "flows_editor_highlight_dataflow",
    "flows_editor_propose_interface",
    "flows_editor_read_interface",
]
