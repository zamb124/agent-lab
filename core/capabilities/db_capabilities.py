"""Действия db для Sandbox и Flows."""

from __future__ import annotations

from pydantic import BaseModel

from core.capabilities.domain import CapabilityDomain
from core.clients.datasource_client import DatasourceClient
from core.datasources.models import DatasourceSchemaArgs, DatasourceSqlCallArgs
from core.types import JsonObject, JsonValue, require_json_object

_DB_OUTPUT_SCHEMA: JsonObject = {
    "type": "object",
    "description": "JSON from DatasourceProtocol (schema / query / execute).",
}


def _dump(payload: BaseModel, label: str) -> JsonObject:
    return require_json_object(payload.model_dump(mode="json"), label)


async def _schema(client: DatasourceClient, args: DatasourceSchemaArgs) -> JsonValue:
    snapshot = await client.introspect(args.datasource_id)
    return _dump(snapshot, "db.schema")


async def _query(client: DatasourceClient, args: DatasourceSqlCallArgs) -> JsonValue:
    result = await client.query(args.datasource_id, args.sql, args.params)
    return _dump(result, "db.query")


async def _execute(client: DatasourceClient, args: DatasourceSqlCallArgs) -> JsonValue:
    result = await client.execute(args.datasource_id, args.sql, args.params)
    return _dump(result, "db.execute")


DB = CapabilityDomain[DatasourceClient](
    "db", tags=["datasources"], output=_DB_OUTPUT_SCHEMA, standard_groups=True
)

DB.declare(
    "schema",
    "Datasource schema",
    "Reads schema (tables and columns) of a company datasource_id. Does not run user SQL. Tag datasources — not tables (SQLite file_id).",
    DatasourceSchemaArgs,
    _schema,
    effects=("read",),
)
DB.declare(
    "query",
    "Datasource SQL query",
    "Runs one SELECT/WITH on a company datasource_id with named :params. Mutating SQL is rejected; use db_execute.",
    DatasourceSqlCallArgs,
    _query,
    effects=("read",),
)
DB.declare(
    "execute",
    "Datasource SQL execute",
    "Runs one INSERT/UPDATE/DELETE on a company datasource_id with named :params. SELECT is rejected; use db_query. Requires approval.",
    DatasourceSqlCallArgs,
    _execute,
    effects=("create", "update", "delete"),
    confirmation_floor="approval",
)
