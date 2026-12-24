"""Provision MCPCatalogEntry → MCPServerConfig per company."""

from __future__ import annotations

from dataclasses import dataclass

from apps.flows.config import get_settings
from apps.flows.src.models.mcp import MCPServerConfig, MCPServerSource, MCPTransportType
from apps.flows.src.models.mcp_catalog import MCPCatalogEntry, MCPCatalogVerifyStatus
from apps.flows.src.services.flow_access_service import FlowAccessService
from apps.flows.src.services.mcp_catalog_ids import server_id_from_catalog_id
from apps.flows.src.services.mcp_sync import sync_mcp_servers
from core.utils.time import utcnow
from core.variables.service import VariablesService


@dataclass(frozen=True)
class MCPCatalogProvisionStats:
    added: int
    updated: int
    skipped_locked: int
    deprecated: int
    sync_ok: int
    sync_failed: int


def _catalog_entry_is_provisionable(entry: MCPCatalogEntry, auto_provision: str) -> bool:
    if auto_provision == "disabled":
        return False
    if entry.is_deprecated:
        return False
    if entry.verify_status not in (
        MCPCatalogVerifyStatus.VERIFIED,
        MCPCatalogVerifyStatus.AUTH_REQUIRED,
    ):
        return False
    if auto_provision == "approved_only":
        return entry.platform_approved
    if auto_provision == "all_verified":
        return True
    raise ValueError(f"Unknown mcp_catalog.auto_provision: {auto_provision!r}")


def catalog_entry_to_server_config(
    entry: MCPCatalogEntry,
    *,
    catalog_auto_provisioned: bool,
) -> MCPServerConfig:
    server_id = server_id_from_catalog_id(entry.catalog_id)
    is_active = entry.verify_status != MCPCatalogVerifyStatus.UNREACHABLE
    return MCPServerConfig(
        server_id=server_id,
        name=entry.title,
        url=entry.upstream_url,
        transport_type=MCPTransportType(entry.transport_type),
        headers=dict(entry.auth_template),
        is_active=is_active,
        description=entry.description,
        source=MCPServerSource.CATALOG,
        catalog_id=entry.catalog_id,
        catalog_snapshot_hash=entry.catalog_snapshot_hash,
        catalog_auto_provisioned=catalog_auto_provisioned,
        override_locked=False,
        override_locked_at=None,
        override_locked_by_user_id=None,
    )


def apply_catalog_entry_to_server(
    *,
    server: MCPServerConfig,
    entry: MCPCatalogEntry,
) -> MCPServerConfig:
    if server.source != MCPServerSource.CATALOG:
        raise ValueError(f"reset_catalog_defaults requires source=catalog, got {server.source.value}")
    if server.catalog_id != entry.catalog_id:
        raise ValueError(
            f"catalog_id mismatch: server={server.catalog_id!r} entry={entry.catalog_id!r}"
        )
    return catalog_entry_to_server_config(entry, catalog_auto_provisioned=server.catalog_auto_provisioned)


@dataclass(frozen=True)
class MCPCatalogChanges:
    added: int
    updated: int
    skipped_locked: int
    deprecated: int
    servers: list[MCPServerConfig]


async def reconcile_mcp_catalog_for_company() -> MCPCatalogChanges:
    """Apply catalog changes before selecting the servers to sync."""
    auto_provision = get_settings().mcp_catalog.auto_provision
    if auto_provision == "disabled":
        return MCPCatalogChanges(0, 0, 0, 0, [])

    entries = await MCPCatalogEntry.list(limit=20_000)
    existing_servers = await MCPServerConfig.for_sync()
    existing_by_catalog_id: dict[str, MCPServerConfig] = {}
    for server in existing_servers:
        if server.catalog_id is not None:
            existing_by_catalog_id[server.catalog_id] = server

    added = 0
    updated = 0
    skipped_locked = 0
    deprecated = 0
    changed: list[MCPServerConfig] = []
    provisionable_ids: set[str] = set()

    for entry in entries:
        if not _catalog_entry_is_provisionable(entry, auto_provision):
            continue
        provisionable_ids.add(entry.catalog_id)
        desired = catalog_entry_to_server_config(entry, catalog_auto_provisioned=True)
        existing = existing_by_catalog_id.get(entry.catalog_id)
        if existing is None:
            _ = await MCPServerConfig.set(desired)
            added += 1
            changed.append(desired)
            continue

        if existing.source != MCPServerSource.CATALOG:
            continue
        if existing.override_locked:
            skipped_locked += 1
            continue

        updates = {
            "name": desired.name,
            "url": desired.url,
            "transport_type": desired.transport_type,
            "headers": desired.headers,
            "description": desired.description,
            "is_active": desired.is_active,
            "catalog_snapshot_hash": desired.catalog_snapshot_hash,
        }
        merged = existing.model_copy(update=updates)
        if merged == existing:
            continue
        _ = await MCPServerConfig.set(merged)
        updated += 1
        changed.append(merged)

    for server in existing_servers:
        if server.source != MCPServerSource.CATALOG:
            continue
        if server.catalog_id is None:
            continue
        if not server.catalog_auto_provisioned:
            continue
        if server.catalog_id in provisionable_ids:
            continue
        if server.override_locked:
            skipped_locked += 1
            continue
        if not server.is_active:
            continue
        inactive = server.model_copy(update={"is_active": False})
        _ = await MCPServerConfig.set(inactive)
        deprecated += 1

    return MCPCatalogChanges(added, updated, skipped_locked, deprecated, changed)


async def provision_mcp_catalog_for_company(
    *,
    variables_service: VariablesService,
    flow_access_service: FlowAccessService,
) -> MCPCatalogProvisionStats:
    changes = await reconcile_mcp_catalog_for_company()
    synced = await sync_mcp_servers(
        variables_service=variables_service, flow_access_service=flow_access_service,
        servers=changes.servers,
    )
    return MCPCatalogProvisionStats(
        added=changes.added,
        updated=changes.updated,
        skipped_locked=changes.skipped_locked,
        deprecated=changes.deprecated,
        sync_ok=synced["servers"],
        sync_failed=synced["failed"],
    )


async def resync_catalog_tools_for_company(
    *,
    variables_service: VariablesService,
    flow_access_service: FlowAccessService,
) -> tuple[int, int]:
    servers = await MCPServerConfig.for_sync()
    synced = await sync_mcp_servers(
        variables_service=variables_service, flow_access_service=flow_access_service,
        servers=[s for s in servers if s.source == MCPServerSource.CATALOG and not s.override_locked],
    )
    return synced["servers"], synced["failed"]


def mark_server_override_locked(
    *,
    server: MCPServerConfig,
    user_id: str,
) -> MCPServerConfig:
    locked_at = utcnow()
    return server.model_copy(
        update={
            "override_locked": True,
            "override_locked_at": locked_at,
            "override_locked_by_user_id": user_id,
        }
    )


def mcp_server_update_triggers_override(
    *,
    server: MCPServerConfig,
    name: str | None,
    url: str | None,
    transport_type: MCPTransportType | None,
    headers: dict[str, str] | None,
    description: str | None,
    is_active: bool | None,
) -> bool:
    if server.source != MCPServerSource.CATALOG:
        return False
    if name is not None and name != server.name:
        return True
    if url is not None and url != server.url:
        return True
    if transport_type is not None and transport_type != server.transport_type:
        return True
    if headers is not None and headers != server.headers:
        return True
    if description is not None and description != server.description:
        return True
    if is_active is not None and is_active != server.is_active:
        return True
    return False
