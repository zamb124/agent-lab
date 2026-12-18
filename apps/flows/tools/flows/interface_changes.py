"""Пакет команд редактора. Страницы и блоки проверяет та же грамматика, что при сохранении."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, TypeAdapter

from core.models import StrictBaseModel
from core.types import JsonObject, require_json_object
from core.ui_document.document import FlowUIBlock, FlowUIBlockId, FlowUIPage, FlowUIPageId


class _CreatePage(StrictBaseModel):
    op: Literal["create_page"]
    page: FlowUIPage


class _PageTarget(StrictBaseModel):
    page_id: FlowUIPageId


class _EditPage(_PageTarget):
    op: Literal["edit_page"]
    page: FlowUIPage


class _PageAction(_PageTarget):
    op: Literal["remove_page", "set_start_page"]


class _Destination(_PageTarget):
    container: str = Field(default="page", min_length=1)
    index: int | None = Field(default=None, ge=0)


class _InsertBlock(_Destination):
    op: Literal["insert_block"]
    block: FlowUIBlock


class _MoveBlock(_Destination):
    op: Literal["move_block"]
    block_id: FlowUIBlockId


class _RemoveBlock(_PageTarget):
    op: Literal["remove_block"]
    block_id: FlowUIBlockId


class _ReplaceBlock(_PageTarget):
    op: Literal["replace_block"]
    block_id: FlowUIBlockId
    block: FlowUIBlock


_Change = Annotated[
    _CreatePage
    | _EditPage
    | _PageAction
    | _InsertBlock
    | _MoveBlock
    | _RemoveBlock
    | _ReplaceBlock,
    Field(discriminator="op"),
]
_CHANGES = TypeAdapter(Annotated[list[_Change], Field(min_length=1, max_length=50)])


def interface_changes(raw: str) -> list[JsonObject]:
    changes = _CHANGES.validate_json(raw)
    result: list[JsonObject] = []
    for change in changes:
        # Правка заголовка/навигации сохраняет неуказанные поля и дерево блоков.
        exclude = None
        if isinstance(change, _EditPage):
            exclude = {"page": FlowUIPage.model_fields.keys() - change.page.model_fields_set}
        result.append(
            require_json_object(change.model_dump(mode="json", exclude=exclude), "interface change")
        )
    return result
