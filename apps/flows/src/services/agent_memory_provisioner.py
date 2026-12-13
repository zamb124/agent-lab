"""Материализация явно названных NetWorkle-пространств памяти из flow resources."""

from __future__ import annotations

from collections.abc import Mapping

from apps.flows.src.models.flow_config import BranchConfig
from apps.flows.src.models.resource import (
    AgentMemoryResourceConfig,
    ResourceDefinition,
    ResourceReference,
    ResourceReferenceInput,
    ResourceType,
)
from apps.flows.src.resources.merge import branch_inherits_resources, node_resource_overrides
from core.clients.crm_client import CrmClient
from core.errors.boundary import PlatformConflictError
from core.types import JsonObject, JsonValue, require_json_object


def _reference(value: ResourceReference | JsonValue) -> ResourceReference:
    if isinstance(value, ResourceReference):
        return value
    if isinstance(value, dict):
        return ResourceReference.model_validate(value)
    raise ValueError("resource reference must be an object")


def _resource_map(value: JsonObject) -> dict[str, ResourceReferenceInput]:
    return {key: _reference(raw) for key, raw in value.items()}


class AgentMemoryNamespaceProvisioner:
    """Создает namespace из шаблона agent_memory при сохранении resource."""

    def __init__(self, crm_client: CrmClient) -> None:
        self._crm_client: CrmClient = crm_client

    async def ensure_resource_definition(self, resource: ResourceDefinition) -> None:
        if resource.resource_type != ResourceType.AGENT_MEMORY:
            return
        await self._ensure_config(resource.config)

    async def ensure_resource_maps(self, *maps: Mapping[str, ResourceReferenceInput] | None) -> None:
        for resource_map in maps:
            if resource_map is None:
                continue
            for raw in resource_map.values():
                ref = _reference(raw)
                config = await self._config_for_reference(ref)
                if config is not None:
                    await self._ensure_config(config)

    async def ensure_flow_shape(
        self,
        *,
        resources: Mapping[str, ResourceReferenceInput] | None,
        branches: Mapping[str, BranchConfig] | None,
        nodes: Mapping[str, JsonObject] | None,
    ) -> None:
        base: Mapping[str, ResourceReferenceInput] = resources if resources is not None else {}
        await self.ensure_resource_maps(base)
        await self._ensure_nodes(nodes, base)
        if branches is None:
            return
        for branch in branches.values():
            await self.ensure_resource_maps(branch.resources)
            inherited = dict(base) if branch_inherits_resources(branch) else {}
            inherited.update(branch.resources)
            await self._ensure_nodes(branch.nodes, inherited)

    async def _ensure_nodes(
        self,
        nodes: Mapping[str, JsonObject] | None,
        inherited: Mapping[str, ResourceReferenceInput],
    ) -> None:
        if nodes is None:
            return
        for node in nodes.values():
            raw = node.get("resources")
            if raw is None:
                continue
            resources = _resource_map(require_json_object(raw, "node.resources"))
            await self.ensure_resource_maps(node_resource_overrides(inherited, resources))

    async def _config_for_reference(self, ref: ResourceReference) -> JsonObject | None:
        if ref.is_inline:
            if ref.resource_type != ResourceType.AGENT_MEMORY:
                return None
            if ref.config is None:
                raise ValueError("agent_memory resource config is required")
            return ref.config
        if ref.resource_id is None:
            raise ValueError("shared resource reference requires resource_id")
        definition = await ResourceDefinition.get(
            ResourceDefinition.resource_row_id_for_active_company(ref.resource_id)
        )
        if definition is None:
            raise ValueError(f"Shared resource '{ref.resource_id}' not found")
        if definition.resource_type != ResourceType.AGENT_MEMORY:
            return None
        if ref.config is None:
            return definition.config
        merged = dict(definition.config)
        merged.update(ref.config)
        return require_json_object(merged, "agent_memory.config")

    async def _ensure_config(self, config: JsonObject) -> None:
        memory_config = AgentMemoryResourceConfig.model_validate(config)
        namespace = memory_config.namespace
        response = await self._crm_client.ensure_namespace(
            name=namespace,
            template_id="agent_memory",
        )
        settings = response.get("crm_settings")
        if not isinstance(settings, dict) or settings.get("agent_memory_bank") is not True:
            raise PlatformConflictError(
                f"Namespace {namespace} is not an agent memory bank",
                error_code="agent_memory_namespace_conflict",
                error_params={"namespace": namespace},
            )
