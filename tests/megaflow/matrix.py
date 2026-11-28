"""Machine-generated inventory of the live sandbox capability surface."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass

from httpx2 import AsyncClient

from core.capabilities import CAPABILITY_LANGUAGES, CapabilityManifest

GATEWAY_MANIFEST_PATH = "/capability-gateway/api/v1/capabilities/manifest"
TOOL_RUNTIME_MANIFEST_PATH = "/flows/api/v1/tool-runtime/manifest"

CONTROL_FLOW_CAPABILITY_NAMES = frozenset(
    {
        "flow.ask_user",
        "tools.ask_user",
        "tools.hitl_operator_task",
        "tools.handoff_to_flow",
        "tools.handback_to_parent",
    }
)


@dataclass(frozen=True)
class LiveCapabilityInventory:
    """Merged inventory exactly matching the runner-visible capability surface."""

    manifest: CapabilityManifest
    gateway_manifest: CapabilityManifest
    tool_manifest: CapabilityManifest

    @property
    def names(self) -> frozenset[str]:
        return frozenset(item.name for item in self.manifest.capabilities)

    @property
    def tool_names(self) -> frozenset[str]:
        return frozenset(name for name in self.names if name.startswith("tools."))

    @property
    def platform_names(self) -> frozenset[str]:
        return frozenset(name for name in self.names if not name.startswith("tools."))

    @property
    def control_flow_names(self) -> frozenset[str]:
        return self.names & CONTROL_FLOW_CAPABILITY_NAMES

    @property
    def digest(self) -> str:
        payload = self.manifest.model_dump(mode="json", exclude_none=True)
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def counts_by_namespace(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for capability in self.manifest.capabilities:
            namespace = capability.name.split(".", 1)[0]
            counts[namespace] = counts.get(namespace, 0) + 1
        return dict(sorted(counts.items()))

    def summary(self) -> dict[str, object]:
        return {
            "digest": self.digest,
            "total": len(self.manifest.capabilities),
            "platform": len(self.platform_names),
            "tools": len(self.tool_names),
            "control_flow": sorted(self.control_flow_names),
            "namespaces": self.counts_by_namespace(),
        }


async def _fetch_manifest(base_url: str, path: str) -> CapabilityManifest:
    async with AsyncClient(timeout=30.0) as client:
        response = await client.get(
            f"{base_url.rstrip('/')}{path}",
            headers={
                "X-Request-Id": "megaflow-inventory-request",
                "X-Trace-Id": "megaflow-inventory-trace",
            },
        )
        _ = response.raise_for_status()
        return CapabilityManifest.model_validate(response.json())


async def fetch_live_inventory(sandbox_services: Mapping[str, str]) -> LiveCapabilityInventory:
    """Fetch and merge gateway/tool-runtime manifests like `RemoteCodeRunner` does."""
    gateway_manifest = await _fetch_manifest(
        sandbox_services["capability_gateway"], GATEWAY_MANIFEST_PATH
    )
    tool_manifest = await _fetch_manifest(
        sandbox_services["flows"], TOOL_RUNTIME_MANIFEST_PATH
    )
    by_name = {capability.name: capability for capability in gateway_manifest.capabilities}
    by_name.update({capability.name: capability for capability in tool_manifest.capabilities})
    manifest = CapabilityManifest(
        version=gateway_manifest.version,
        capabilities=[by_name[name] for name in sorted(by_name)],
    )
    return LiveCapabilityInventory(
        manifest=manifest,
        gateway_manifest=gateway_manifest,
        tool_manifest=tool_manifest,
    )


def validate_inventory_contract(inventory: LiveCapabilityInventory) -> list[str]:
    """Return contract violations; an empty list means the inventory is usable."""
    errors: list[str] = []
    seen: set[str] = set()
    for capability in inventory.manifest.capabilities:
        if capability.name in seen:
            errors.append(f"duplicate capability name: {capability.name}")
        seen.add(capability.name)
        if not capability.sdk_namespace:
            errors.append(f"missing sdk_namespace: {capability.name}")
        if not capability.sdk_method:
            errors.append(f"missing sdk_method: {capability.name}")
        missing_languages = sorted(set(CAPABILITY_LANGUAGES) - set(capability.languages))
        if missing_languages:
            errors.append(
                f"{capability.name}: missing languages {','.join(missing_languages)}"
            )
    if "tools.call" in inventory.names:
        errors.append("tools.call must not be exposed as a sandbox capability")
    if "tools.call_builtin" in inventory.names:
        errors.append("tools.call_builtin must not be exposed as a sandbox capability")
    return errors
