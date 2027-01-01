"""Builtin tools Board / columns для flow-employee / Lara."""

from __future__ import annotations

from pydantic import Field

from apps.flows.src.tools.sandbox_tool import sandbox_tool
from core.models import StrictBaseModel

_TAGS = ["worktracker"]


class BoardColumnInput(StrictBaseModel):
    board_column_id: str = Field(..., min_length=1, description="Стабильный id колонки.")
    label: str = Field(..., min_length=1, description="Подпись колонки.")
    item_state: str = Field(
        ...,
        description="WorkItemState колонки: open|in_progress|blocked|done|cancelled|failed.",
    )
    position: int = Field(..., ge=0, description="Порядок колонки слева направо (0-based).")


class WorkBoardListArgs(StrictBaseModel):
    namespace: str | None = Field(
        default=None,
        description="Фильтр namespace. Omit/null — все / ensure generic.",
    )


class WorkBoardGetArgs(StrictBaseModel):
    board_id: str = Field(..., min_length=1, description="board_id из list/create.")


class WorkBoardCreateArgs(StrictBaseModel):
    name: str = Field(..., min_length=1, description="Имя доски.")
    namespace: str | None = Field(
        default=None,
        description="Namespace доски. Omit/null — company default.",
    )
    board_key: str = Field(
        default="generic",
        description="Логический ключ: generic | operator | task | task:<subtype>.",
    )
    columns: list[BoardColumnInput] = Field(
        default_factory=list,
        description="Колонки. Пустой список — стандартные To do / In progress / Done.",
    )


class WorkBoardUpdateArgs(StrictBaseModel):
    board_id: str = Field(..., min_length=1, description="board_id для update.")
    name: str | None = Field(default=None, description="Новое имя. Omit — не менять.")
    columns: list[BoardColumnInput] | None = Field(
        default=None,
        description="Полная замена колонок. Omit — не менять.",
    )


work_board_list = sandbox_tool(
    name="work_board_list",
    description=(
        "Lists WorkItem boards for the company (ensures generic board if empty). "
        "Use before work_item_move to learn board_id / board_column_id. "
        "Returns items[] with board_id, name, board_key, columns."
    ),
    tags=_TAGS,
    parameters_model=WorkBoardListArgs,
    effects=["read"],
)


work_board_get = sandbox_tool(
    name="work_board_get",
    description=(
        "Loads one board by board_id including columns (board_column_id, label, item_state). "
        "Call before move to pick the target column. Never invent board_id."
    ),
    tags=_TAGS,
    parameters_model=WorkBoardGetArgs,
    effects=["read"],
)


work_board_create = sandbox_tool(
    name="work_board_create",
    description=(
        "Creates a board with optional columns (default To do / In progress / Done). "
        "Returns board_id and columns. Use work_item_move with board_column_id afterwards."
    ),
    tags=_TAGS,
    parameters_model=WorkBoardCreateArgs,
    effects=["create"],
    confirmation_floor="preview",
)


work_board_update = sandbox_tool(
    name="work_board_update",
    description=(
        "Updates board name and/or replaces columns entirely. "
        "Omit fields you do not change. Returns updated board payload."
    ),
    tags=_TAGS,
    parameters_model=WorkBoardUpdateArgs,
    effects=["update"],
    confirmation_floor="preview",
)
