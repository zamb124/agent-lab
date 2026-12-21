"""
Дефолтные MCP серверы компании.
"""

from __future__ import annotations

from apps.flows.config import get_settings
from apps.flows.src.models.mcp import MCPServerConfig, MCPServerSource, MCPTransportType
from core.search import PUBLIC_SEARCH_WALL_TIME_SECONDS


def _platform_url(server_id: str) -> str:
    base = get_settings().server.get_service_url(server_id).rstrip("/")
    return f"{base}/{server_id}/api/v1/mcp"


def is_platform_endpoint(config: MCPServerConfig) -> bool:
    return (
        config.source == MCPServerSource.PLATFORM
        and config.server_id in {"browser", "search"}
        and config.transport_type == MCPTransportType.HTTP
        and config.url == _platform_url(config.server_id)
        and not config.headers
    )


def build_default_mcp_servers() -> list[MCPServerConfig]:
    return [
        MCPServerConfig(
            server_id="browser",
            name="Browser Runtime",
            url=_platform_url("browser"),
            transport_type=MCPTransportType.HTTP,
            headers={},
            propagate_platform_context=True,
            is_active=True,
            description="Platform Browser Runtime MCP (JSON-RPC 2.0)",
            source=MCPServerSource.PLATFORM,
        ),
        MCPServerConfig(
            server_id="search",
            name="Search",
            url=_platform_url("search"),
            transport_type=MCPTransportType.HTTP,
            headers={},
            propagate_platform_context=True,
            is_active=True,
            description="Platform Search MCP (SERP providers, suggestions, result insights)",
            source=MCPServerSource.PLATFORM,
            request_timeout_seconds=PUBLIC_SEARCH_WALL_TIME_SECONDS,
        ),
    ]
