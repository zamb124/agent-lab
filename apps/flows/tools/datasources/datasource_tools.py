"""Builtin tools: live company datasources (datasource_id)."""

from __future__ import annotations

from pydantic import BaseModel

from apps.flows.src.state import ExecutionState
from apps.flows.src.tools.decorator import tool
from apps.flows.tools.tool_access import STANDARD_USER_TOOL_GROUPS
from core.clients.datasource_client import DatasourceClient
from core.datasources.models import DatasourceSchemaArgs, DatasourceSqlCallArgs
from core.types import JsonObject, require_json_object

_TAGS = ["datasources"]
_PERM = list(STANDARD_USER_TOOL_GROUPS)


def _dump(payload: BaseModel, label: str) -> JsonObject:
    return require_json_object(payload.model_dump(mode="json"), label)


@tool(
    name="db_schema",
    description=(
        "Reads schema (tables and columns) of a company datasource_id. "
        "Does not run user SQL. Tag datasources — not tables (SQLite file_id)."
    ),
    tags=_TAGS,
    permission=_PERM,
    parameters_model=DatasourceSchemaArgs,
    effects=["read"],
)
async def db_schema(
    datasource_id: str, *, state: ExecutionState, datasource_client: DatasourceClient
) -> JsonObject:
    _ = state
    snapshot = await datasource_client.introspect(datasource_id)
    return _dump(snapshot, "db_schema.result")


@tool(
    name="db_query",
    description=(
        "Runs one SELECT/WITH on a company datasource_id with named :params. "
        "Mutating SQL is rejected; use db_execute."
    ),
    tags=_TAGS,
    permission=_PERM,
    parameters_model=DatasourceSqlCallArgs,
    effects=["read"],
)
async def db_query(
    datasource_id: str,
    sql: str,
    params: JsonObject,
    *,
    state: ExecutionState,
    datasource_client: DatasourceClient,
) -> JsonObject:
    _ = state
    result = await datasource_client.query(datasource_id, sql, params)
    return _dump(result, "db_query.result")


@tool(
    name="db_execute",
    description=(
        "Runs one INSERT/UPDATE/DELETE on a company datasource_id with named :params. "
        "SELECT is rejected; use db_query. Requires approval."
    ),
    tags=_TAGS,
    permission=_PERM,
    parameters_model=DatasourceSqlCallArgs,
    effects=["create", "update", "delete"],
    confirmation_floor="approval",
)
async def db_execute(
    datasource_id: str,
    sql: str,
    params: JsonObject,
    *,
    state: ExecutionState,
    datasource_client: DatasourceClient,
) -> JsonObject:
    _ = state
    result = await datasource_client.execute(datasource_id, sql, params)
    return _dump(result, "db_execute.result")
