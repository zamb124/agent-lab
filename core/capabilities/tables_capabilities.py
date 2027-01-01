"""Действия tables для Sandbox и Flows."""

from __future__ import annotations

from pydantic import BaseModel, Field

from core.capabilities.domain import CapabilityDomain
from core.data_tables.models import (
    DataTableAddColumnRequest,
    DataTableColumnSpec,
    DataTableColumnType,
    DataTableCreateTableRequest,
    DataTableScope,
    TablesDeleteRowsArgs,
    TablesFileIdArgs,
    TablesInsertArgs,
    TablesQueryArgs,
    TablesUpdateArgs,
)
from core.data_tables.service import DataTableService
from core.files.models import FileRecord
from core.types import JsonObject, JsonValue, require_json_object

_TABLES_OUTPUT_SCHEMA: JsonObject = {
    "type": "object",
    "description": "JSON from DataTableService (file_id / schema / rows, no HTTP envelope).",
}


class TablesCreateArgs(BaseModel):
    original_name: str
    scope: DataTableScope
    flow_id: str | None = None
    session_id: str | None = None
    namespace: str | None = None
    tables: list[DataTableCreateTableRequest] = Field(default_factory=list)

    async def create(self, service: DataTableService) -> FileRecord:
        return await service.create(
            original_name=self.original_name,
            scope=self.scope,
            flow_id=self.flow_id,
            session_id=self.session_id,
            tables=self.tables,
            namespace=self.namespace,
        )


class TablesCreateTableArgs(BaseModel):
    file_id: str
    name: str
    columns: list[DataTableColumnSpec]


class TablesAddColumnArgs(BaseModel):
    file_id: str
    table_name: str
    name: str
    column_type: DataTableColumnType
    not_null: bool = False


def _dump(payload: BaseModel, label: str) -> JsonObject:
    return require_json_object(payload.model_dump(mode="json"), label)


async def _create(service: DataTableService, args: TablesCreateArgs) -> JsonValue:
    return _dump(await args.create(service), "tables.create")


async def _snapshot(service: DataTableService, args: TablesFileIdArgs) -> JsonValue:
    snapshot = await service.snapshot(args.file_id)
    return _dump(snapshot, "tables.snapshot")


async def _create_table(service: DataTableService, args: TablesCreateTableArgs) -> JsonValue:
    snapshot = await service.create_table(
        args.file_id,
        DataTableCreateTableRequest(name=args.name, columns=args.columns),
    )
    return _dump(snapshot, "tables.create_table")


async def _add_column(service: DataTableService, args: TablesAddColumnArgs) -> JsonValue:
    snapshot = await service.add_column(
        args.file_id,
        args.table_name,
        DataTableAddColumnRequest(
            name=args.name,
            column_type=args.column_type,
            not_null=args.not_null,
        ),
    )
    return _dump(snapshot, "tables.add_column")


async def _query(service: DataTableService, args: TablesQueryArgs) -> JsonValue:
    result = await service.query(args.file_id, args.sql)
    return _dump(result, "tables.query")


async def _insert(service: DataTableService, args: TablesInsertArgs) -> JsonValue:
    row_ids = await service.insert_rows(args.file_id, args.table_name, args.rows)
    return require_json_object({"row_ids": row_ids}, "tables.insert")


async def _update(service: DataTableService, args: TablesUpdateArgs) -> JsonValue:
    await service.update_row(args.file_id, args.table_name, args.row_id, args.values)
    return require_json_object({"status": "updated"}, "tables.update")


async def _delete_rows(service: DataTableService, args: TablesDeleteRowsArgs) -> JsonValue:
    deleted = await service.delete_rows(args.file_id, args.table_name, args.row_ids)
    return require_json_object({"deleted": deleted}, "tables.delete_rows")


TABLES = CapabilityDomain[DataTableService](
    "tables", tags=["tables"], output=_TABLES_OUTPUT_SCHEMA, standard_groups=True
)

TABLES.declare(
    "create",
    "Create DataTable file",
    "Creates a SQLite DataTable FileRecord. scope is flow_asset, flow_session or office_document.",
    TablesCreateArgs,
    _create,
    tool=False,
)
TABLES.declare(
    "list",
    "List DataTable schema",
    "Lists named SQL tables inside a DataTable file_id (schema snapshot, not row dump).",
    TablesFileIdArgs,
    _snapshot,
    effects=("read",),
)
TABLES.declare(
    "schema",
    "Get DataTable schema",
    "Returns schema snapshot for file_id.",
    TablesFileIdArgs,
    _snapshot,
    tool=False,
)
TABLES.declare(
    "create_table",
    "Create table inside DataTable",
    "Adds a named SQL table with typed columns.",
    TablesCreateTableArgs,
    _create_table,
    tool=False,
)
TABLES.declare(
    "add_column",
    "Add DataTable column",
    "Adds a typed column to an existing table.",
    TablesAddColumnArgs,
    _add_column,
    tool=False,
)
TABLES.declare(
    "query",
    "Query DataTable SQL",
    "Runs one SELECT/INSERT/UPDATE/DELETE against user tables of a DataTable file_id. DDL, ATTACH, PRAGMA and multiple statements are forbidden.",
    TablesQueryArgs,
    _query,
    effects=("read",),
)
TABLES.declare(
    "insert",
    "Insert DataTable rows",
    "Inserts rows into a named table of a DataTable file_id. Returns new row_id values.",
    TablesInsertArgs,
    _insert,
    effects=("create",),
    confirmation_floor="preview",
)
TABLES.declare(
    "update",
    "Update DataTable row",
    "Updates one row of a DataTable by row_id.",
    TablesUpdateArgs,
    _update,
    effects=("update",),
    confirmation_floor="preview",
)
TABLES.declare(
    "delete_rows",
    "Delete DataTable rows",
    "Deletes rows by row_id from a named table of a DataTable file_id.",
    TablesDeleteRowsArgs,
    _delete_rows,
    effects=("delete",),
    confirmation_floor="approval",
)
