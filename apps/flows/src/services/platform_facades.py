"""Helpers for flows process: MCP, Google auth re-export.

Builtin tools use XxxClient — not this module.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from apps.flows.src.models.mcp import MCPServerConfig
from apps.flows.src.services.google_workspace_client import GoogleWorkspaceClient
from apps.flows.src.services.mcp_client import MCPClient
from core.clients.files_client import FilesClient
from core.clients.google_workspace_auth import GoogleAuthMaterial
from core.types import JsonObject

if TYPE_CHECKING:
    from apps.flows.src.models.mcp import MCPCallResult
    from apps.flows.src.state import ExecutionState

async def get_mcp_client(
    server_id: str,
    *,
    state: "ExecutionState | None" = None,
    timeout: float = 60.0,
) -> MCPClient:
    """Вернуть MCP-клиент по `server_id` для trusted platform code."""
    if server_id.strip() == "":
        raise ValueError("server_id is required")
    config = await MCPServerConfig.get(MCPServerConfig.server_row_id_for_active_company(server_id.strip()))
    if config is None:
        raise ValueError(f"MCP server not found: {server_id}")
    variables: JsonObject = state.variables if state is not None else {}
    return await MCPClient.open(config, variables, timeout)


async def call_mcp_tool(
    server_id: str,
    tool_name: str,
    arguments: JsonObject | None = None,
    *,
    state: "ExecutionState | None" = None,
    timeout: float = 60.0,
) -> "MCPCallResult":
    """Вызвать MCP tool и вернуть `MCPCallResult`."""
    if tool_name.strip() == "":
        raise ValueError("tool_name is required")
    client = await get_mcp_client(server_id, state=state, timeout=timeout)
    return await client.call_tool(tool_name.strip(), arguments if arguments is not None else {})


async def get_file_bytes(file_id: str, *, files_client: FilesClient) -> bytes:
    """Скачивает содержимое файла по ID (FileRepository + S3)."""
    return await files_client.get_bytes(file_id)


async def get_google_oauth_token(
    state: "ExecutionState",
    service: str,
    google_workspace_client: GoogleWorkspaceClient,
) -> str:
    """Thin helper: resolve auth and return access_token only."""
    _ = service
    material = await google_workspace_client.resolve_auth(state)
    if material.access_token is None or material.access_token.strip() == "":
        raise ValueError(
            "get_google_oauth_token requires OAuth access_token; "
            + "company SA needs GoogleWorkspaceClient().resolve_auth"
        )
    return material.access_token


__all__ = [
    "GoogleAuthMaterial",
    "call_mcp_tool",
    "get_file_bytes",
    "get_google_oauth_token",
    "get_mcp_client",
]
