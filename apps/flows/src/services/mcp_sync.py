"""
Синхронизация MCP tools в tool_repository.

Единая точка для UI (`POST .../mcp/servers/{id}/sync`), фоновой инициализации компании
и любых других вызовов: один контракт записи `ToolReference` и очистки `cached_tools`.
"""

from __future__ import annotations

from apps.flows.src.models.enums import CodeMode
from apps.flows.src.models.mcp import MCPDiscoveredTool, MCPServerConfig
from apps.flows.src.models.tool_reference import ToolReference
from apps.flows.src.services.flow_access_service import FlowAccessService
from apps.flows.src.services.mcp_client import MCPClient
from apps.flows.src.services.mcp_defaults import build_default_mcp_servers
from apps.flows.tools.builtin_specs import require_not_builtin_tool_id
from core.context import require_active_company
from core.integrations.mcp import mcp_tool_reference_id
from core.logging import get_logger
from core.types import JsonObject
from core.utils.chunked_async import run_bounded_map
from core.utils.time import utcnow
from core.variables import VarResolver
from core.variables.service import VariablesService

logger = get_logger(__name__)


async def resolve_mcp_client_variables(
    variables_service: VariablesService,
    server_config: MCPServerConfig,
) -> JsonObject:
    """Переменные компании для @var: в заголовках внешнего MCP."""
    if not any(VarResolver.contains_reference(value) for value in server_config.headers.values()):
        return {}
    return await variables_service.get_company_variables_map()


async def sync_mcp_server_tools(
    *,
    variables_service: VariablesService,
    flow_access_service: FlowAccessService,
    server_config: MCPServerConfig,
) -> tuple[list[str], list[MCPDiscoveredTool]]:
    """
    Запрашивает tools/list у MCP сервера и upsert'ит их как ToolReference (code_mode=mcp_tool).

    Удаляет из `tool_repository` записи, которые были в `server_config.cached_tools`,
    но больше не пришли с сервера (как при ручном sync из UI).

    Возвращает (tool_ids, список инструментов с MCP) для HTTP-ответа и логов.
    """
    variables = await resolve_mcp_client_variables(variables_service, server_config)
    client = await MCPClient.open(server_config, variables=variables)
    tools = await client.list_tools()

    server_id = server_config.server_id
    previous_cached = list(server_config.cached_tools)
    tool_ids: list[str] = []
    company = require_active_company()

    for t in tools:
        tool_id = mcp_tool_reference_id(server_id, t.tool_name)
        tool_ids.append(tool_id)
        description = t.description if t.description is not None else f"MCP tool: {t.tool_name}"
        tool_ref = ToolReference(
            tool_id=tool_id,
            title=t.title if t.title is not None else t.tool_name,
            description=description,
            parameters_schema=t.parameters_schema,
            code_mode=CodeMode.MCP_TOOL,
            mcp_server_id=server_id,
            mcp_tool_name=t.tool_name,
            mcp_schema_hash=t.schema_hash,
            mcp_schema_version=t.schema_version,
            mcp_output_schema=t.output_schema,
            mcp_annotations=t.annotations,
            mcp_execution=t.execution,
            tags=["mcp", f"mcp:{server_id}"],
        )
        _ = await ToolReference.set(tool_ref)
        await flow_access_service.sync_tool_saved(
            tool_id,
            company_id=company.company_id,
            permission=tool_ref.permission,
        )

    for cached_tool_id in previous_cached:
        if cached_tool_id not in tool_ids:
            require_not_builtin_tool_id(cached_tool_id, source="mcp cached_tools")
            _ = await ToolReference.delete_by_id(ToolReference.row_id_for_active_company(cached_tool_id))
            await flow_access_service.sync_tool_deleted(
                cached_tool_id, company_id=company.company_id
            )

    server_config.cached_tools = tool_ids
    server_config.last_sync_at = utcnow()
    _ = await MCPServerConfig.set(server_config)

    logger.info("flows.mcp.server.synced.server_id.tools", server_id=server_id, tools=len(tool_ids))
    return tool_ids, tools


async def ensure_default_mcp_servers_for_company() -> list[MCPServerConfig]:
    """
    Upsert'ит дефолтные MCP серверы компании.
    """
    servers = build_default_mcp_servers()
    for s in servers:
        _ = await MCPServerConfig.set(s)
    return servers


async def sync_mcp_servers(
    *,
    variables_service: VariablesService,
    flow_access_service: FlowAccessService,
    servers: list[MCPServerConfig] | None = None,
) -> dict[str, int]:
    """Refresh active servers once. An empty selection never means the entire company."""
    if servers is None:
        servers = await MCPServerConfig.for_sync()
    active = {server.server_id: server for server in servers if server.is_active}

    async def sync(server: MCPServerConfig) -> int | None:
        try:
            tool_ids, _ = await sync_mcp_server_tools(
                variables_service=variables_service,
                flow_access_service=flow_access_service,
                server_config=server,
            )
        except Exception as exc:
            logger.warning(
                "flows.mcp.server.auto.sync.skipped", server_id=server.server_id, error=exc, exc_info=True,
            )
            return None
        return len(tool_ids)

    counts = await run_bounded_map(list(active.values()), sync, max_concurrent=4)
    failed = counts.count(None)
    return {
        "servers": len(counts) - failed,
        "tools": sum(count for count in counts if count is not None),
        "failed": failed,
    }
