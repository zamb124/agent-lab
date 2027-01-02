"""Builtin tools: platform DataTable SQLite files (file_id)."""

from __future__ import annotations

from typing import ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

from apps.flows.src.tools.sandbox_tool import sandbox_tool
from apps.flows.tools.tool_access import STANDARD_USER_TOOL_GROUPS
from core.data_tables.models import (
    DataTableColumnSpec,
)

_TAGS = ["tables"]
_PERM = list(STANDARD_USER_TOOL_GROUPS)
DataTableScopeArg = Literal["flow_asset", "flow_session"]


class TablesCreateArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    name: str = Field(
        description="Human-readable DataTable name; base of the .sqlite filename when original_name is not set",
    )
    columns: list[DataTableColumnSpec] = Field(description="Column definitions of the first table")
    scope: DataTableScopeArg = Field(
        "flow_session",
        description="flow_session — lives with the session TTL; flow_asset — permanent file under Flows/{flow}",
    )
    table_name: str = Field("data", description="Name of the first SQL table to create")
    original_name: str | None = Field(
        None,
        description="Explicit .sqlite filename; defaults to {name}.sqlite",
    )


class TablesSchemaArgs(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    file_id: str = Field(description="file_id of the DataTable (.sqlite) file")
    table_name: str | None = Field(
        None, description="Table to create; omit to only read the schema"
    )
    columns: list[DataTableColumnSpec] | None = Field(
        None,
        description="Column definitions; a single-item list on an existing table adds one column",
    )


tables_create = sandbox_tool(
    name="tables_create",
    description=(
        "Creates a platform DataTable SQLite file (Documents) and a first named table. "
        "scope=flow_session lives with the session TTL; flow_asset is permanent under Flows/{flow}. "
        "Returns file_id. Use tables_insert / tables_query afterwards."
    ),
    tags=_TAGS,
    parameters_model=TablesCreateArgs,
    present_files=True,
    permission=_PERM,
    effects=["create"],
    confirmation_floor="preview",
)


tables_schema = sandbox_tool(
    name="tables_schema",
    description=(
        "Reads schema of a DataTable file_id, or adds a table (table_name + columns) "
        "or a column when columns is a single-item list and the table already exists."
    ),
    tags=_TAGS,
    parameters_model=TablesSchemaArgs,
    permission=_PERM,
    effects=["read", "update"],
    confirmation_floor="preview",
)
