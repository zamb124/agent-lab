"""
Дефолтные MCP серверы компании.
"""

from __future__ import annotations

from dataclasses import dataclass

from apps.flows.config import get_settings
from apps.flows.src.models.mcp import MCPServerConfig, MCPServerSource, MCPTransportType
from core.search import PUBLIC_SEARCH_WALL_TIME_SECONDS


@dataclass(frozen=True, slots=True)
class _MCPService:
    name: str
    description: str
    timeout: int | None = None


PLATFORM_MCP_SERVICES = {
    "browser": _MCPService("Browser Runtime", "Platform Browser Runtime MCP (JSON-RPC 2.0)"),
    "search": _MCPService(
        "Search",
        "Platform Search MCP (SERP providers, suggestions, result insights)",
        PUBLIC_SEARCH_WALL_TIME_SECONDS,
    ),
}


def _platform_url(server_id: str) -> str:
    base = get_settings().server.get_service_url(server_id).rstrip("/")
    return f"{base}/{server_id}/api/v1/mcp"


def is_platform_endpoint(config: MCPServerConfig) -> bool:
    return (
        config.source == MCPServerSource.PLATFORM
        and config.server_id in PLATFORM_MCP_SERVICES
        and config.transport_type == MCPTransportType.HTTP
        and config.url == _platform_url(config.server_id)
        and not config.headers
    )


def build_default_mcp_servers() -> list[MCPServerConfig]:
    return [
        MCPServerConfig(
            server_id=server_id,
            name=service.name,
            url=_platform_url(server_id),
            transport_type=MCPTransportType.HTTP,
            headers={},
            propagate_platform_context=True,
            is_active=True,
            description=service.description,
            source=MCPServerSource.PLATFORM,
            request_timeout_seconds=service.timeout,
        )
        for server_id, service in PLATFORM_MCP_SERVICES.items()
    ]
