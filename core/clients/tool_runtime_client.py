"""Fresh tool definitions from Flows for SDK assembly in Flows and Sandbox."""

from __future__ import annotations

import asyncio
from collections.abc import Collection

from core.capabilities import CapabilityManifest
from core.clients.service_client import ServiceClient, ServiceClientError
from core.logging import get_logger

logger = get_logger(__name__)


async def load_tool_manifest(
    client: ServiceClient,
    *,
    names: Collection[str] | None,
    timeout: float,
    retry_delays: tuple[float, ...] = (),
) -> CapabilityManifest:
    """None requests the full catalog. An empty selection never crosses the service boundary."""
    selected = None if names is None else {name for name in names if name.startswith("tools.")}
    if selected is not None and not selected:
        return CapabilityManifest(version="capabilities.v1")
    params = {"allowed_capabilities": ",".join(sorted(selected))} if selected else None
    retries = iter(retry_delays)
    while True:
        try:
            raw = await client.get("flows", "/flows/api/v1/tool-runtime/manifest", params=params, timeout=timeout)
        except ServiceClientError as exc:
            delay = next(retries, None)
            if delay is None:
                raise
            logger.warning("flows.tool_manifest.retry", retry_delay=delay, error=str(exc))
            await asyncio.sleep(delay)
            continue
        manifest = CapabilityManifest.model_validate(raw)
        if selected is None:
            return manifest
        return CapabilityManifest(
            version=manifest.version,
            capabilities=[item for item in manifest.capabilities if item.name in selected],
        )
