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
    parse_memory_config,
)
from apps.flows.src.resources.merge import (
    branch_inherits_resources,
    merge_flow_skill_node_resource_maps,
)
from apps.flows.src.runtime.agent_memory_resource import resolve_agent_memory_settings_for_runtime
from core.clients.networkle_client import NetworkleClient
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

    def __init__(self, networkle_client: NetworkleClient) -> None:
        self._networkle_client: NetworkleClient = networkle_client

    async def ensure_resource_definition(self, resource: ResourceDefinition) -> None:
        if resource.resource_type != ResourceType.AGENT_MEMORY:
            return
        config = parse_memory_config(resource.config)
        if isinstance(config, AgentMemoryResourceConfig):
            await self._ensure_config(config)

    async def ensure_resource_maps(self, *maps: Mapping[str, ResourceReferenceInput] | None) -> None:
        unique: dict[str, AgentMemoryResourceConfig] = {}
        for resource_map in maps:
            if not resource_map:
                continue
            configs = await resolve_agent_memory_settings_for_runtime(
                flow_resources=resource_map, skill_resources=None, node_resources_raw={}
            )
            for config in configs or []:
                if isinstance(config, AgentMemoryResourceConfig):
                    unique[config.namespace] = config
        for config in unique.values():
            await self._ensure_config(config)

    async def ensure_flow_shape(
        self,
        *,
        resources: Mapping[str, ResourceReferenceInput] | None,
        branches: Mapping[str, BranchConfig] | None,
        nodes: Mapping[str, JsonObject] | None,
    ) -> None:
        base: Mapping[str, ResourceReferenceInput] = resources if resources is not None else {}
        # Сначала проверяем комбинации, затем создаём каждое пространство один раз.
        maps = self._effective_maps(base, nodes)
        for branch in (branches or {}).values():
            inherited = dict(base) if branch_inherits_resources(branch) else {}
            inherited.update(branch.resources)
            maps.extend(self._effective_maps(inherited, branch.nodes))
        await self.ensure_resource_maps(*maps)

    @staticmethod
    def _effective_maps(
        inherited: Mapping[str, ResourceReferenceInput],
        nodes: Mapping[str, JsonObject] | None,
    ) -> list[Mapping[str, ResourceReferenceInput]]:
        result: list[Mapping[str, ResourceReferenceInput]] = [inherited]
        for node in (nodes or {}).values():
            raw = node.get("resources")
            if raw:
                resources = _resource_map(require_json_object(raw, "node.resources"))
                result.append(merge_flow_skill_node_resource_maps(inherited, None, resources))
        return result

    async def _ensure_config(self, memory_config: AgentMemoryResourceConfig) -> None:
        namespace = memory_config.namespace
        response = await self._networkle_client.ensure_namespace(
            name=namespace,
            template_id="agent_memory",
        )
        settings = response.get("networkle_settings")
        if not isinstance(settings, dict) or settings.get("agent_memory_bank") is not True:
            raise PlatformConflictError(
                f"Namespace {namespace} is not an agent memory bank",
                error_code="agent_memory_namespace_conflict",
                error_params={"namespace": namespace},
            )
