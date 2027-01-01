"""Client tools браузерного редактора flow: навигация и чтение выделения поверх канонического
ClientToolsInterrupt. Исполняет их вкладка браузера с открытым редактором — никакого нового
control protocol. Если ход не из клиента с редактором (metadata.client_tools не содержит имя
инструмента), волна не паркуется бессмысленно: LLM получает явный [error]-ответ и может
предложить пользователю открыть редактор. Изменения локального черновика возможны только после
подтверждения во вкладке редактора.
"""

from __future__ import annotations

from typing import ClassVar, Self

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_serializer, model_validator

from apps.flows.src.tools.sandbox_tool import sandbox_tool
from apps.flows.tools.flows.interface_changes import interface_changes
from core.types import JsonObject

FLOWS_EDITOR_TAG = "flows_editor"

class FlowsEditorGetSelectionArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")


class FlowsEditorNodeTargetArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", str_strip_whitespace=True)

    node_id: str = Field(
        ...,
        min_length=1,
        description="ID ноды в открытом редакторе. Не выдумывай — бери из контекста экрана или flows_list_nodes.",
    )


flows_editor_get_selection = sandbox_tool(
    name="flows_editor_get_selection",
    description=(
        "Читает живое выделение браузерного редактора flow: открытые flow_id/branch, выбранные "
        "ноды (включая мультивыделение) и флаг несохранённых изменений. Работает только когда "
        "у пользователя открыт редактор в браузере — иначе вернёт ошибку, предложи открыть редактор."
    ),
    tags=[FLOWS_EDITOR_TAG],
    parameters_model=FlowsEditorGetSelectionArgs,
    effects=["read"],
)


flows_editor_focus_node = sandbox_tool(
    name="flows_editor_focus_node",
    description=(
        "Выбирает ноду в открытом редакторе flow и центрирует канвас на ней — пользователь видит, "
        "о чём речь. Работает только когда у пользователя открыт редактор в браузере."
    ),
    tags=[FLOWS_EDITOR_TAG],
    parameters_model=FlowsEditorNodeTargetArgs,
)


flows_editor_highlight_dataflow = sandbox_tool(
    name="flows_editor_highlight_dataflow",
    description=(
        "Подсвечивает входящие и исходящие dataflow-связи ноды в открытом редакторе — полезно, "
        "когда объясняешь пользователю, как данные текут через ноду. Требует открытый редактор."
    ),
    tags=[FLOWS_EDITOR_TAG],
    parameters_model=FlowsEditorNodeTargetArgs,
)


class _InterfaceTarget(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    flow_id: str = Field(min_length=1, description="Идентификатор графа, открытого в редакторе.")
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

    _changes: list[JsonObject] = PrivateAttr()

    @model_validator(mode="after")
    def validate_changes(self) -> Self:
        self._changes = interface_changes(self.changes_json)
        return self

    @model_serializer
    def client_arguments(self) -> JsonObject:
        return {
            "flow_id": self.flow_id, "branch_id": self.branch_id,
            "revision": self.revision, "changes": list(self._changes),
        }


flows_editor_read_interface = sandbox_tool(
    name="flows_editor_read_interface",
    description=(
        "Читает локальный черновик интерфейса в открытом редакторе. Возвращает индекс страниц, "
        "одну страницу с блоками, выделение, revision и справку по запрошенным типам блоков."
    ),
    tags=[FLOWS_EDITOR_TAG],
    parameters_model=_ReadInterface,
    effects=["read"],
)


flows_editor_propose_interface = sandbox_tool(
    name="flows_editor_propose_interface",
    description=(
        "Предлагает пакет правок страниц и блоков по revision живого черновика. "
        "Редактор показывает изменения пользователю и применяет их одним отменяемым шагом "
        "только после подтверждения. Не сохраняет и не публикует flow."
    ),
    tags=[FLOWS_EDITOR_TAG],
    parameters_model=_ProposeInterface,
    effects=["update"],
)


__all__ = [
    "FLOWS_EDITOR_TAG",
    "flows_editor_focus_node",
    "flows_editor_get_selection",
    "flows_editor_highlight_dataflow",
    "flows_editor_propose_interface",
    "flows_editor_read_interface",
]
