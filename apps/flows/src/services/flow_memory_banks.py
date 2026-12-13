"""Банки памяти flow для чата: скан ресурсов ветки, фильтр show_in_chat — мозг в шапке чата."""

from __future__ import annotations

from apps.flows.src.models import FlowConfig, ResourceType
from apps.flows.src.models.resource import (
    AgentMemoryResourceConfig,
    ResourceDefinition,
    ResourceReference,
)
from apps.flows.src.resources.merge import (
    branch_inherits_resources,
    branch_nodes,
    merge_shared_definition_config_with_patch,
    node_resource_overrides,
)
from core.types import require_json_object
from core.ui_document.interface import FlowInterfaceMemoryBank


async def scan_flow_memory_banks(config: FlowConfig, branch_id: str) -> list[FlowInterfaceMemoryBank]:
    """Собирает банки памяти ветки: union flow-ресурсов и ресурсов всех нод.

    Честный скан конфига, а не runtime-состояния: мозг виден в чате до первого
    обращения — пользователь знает, что агент помнит, с самого первого экрана.
    Банки с show_in_chat=False не показываются; дубликаты по namespace сливаются.
    """
    branch = config.branches.get(branch_id)
    inherited = dict(config.resources) if branch_inherits_resources(branch) else {}
    if branch is not None:
        inherited.update(branch.resources)
    refs = list(inherited.values())
    for node in branch_nodes(config.nodes, branch).values():
        raw = node.get("resources")
        if raw is None:
            continue
        resources = {key: ResourceReference.model_validate(value)
                     for key, value in require_json_object(raw, "node.resources").items()}
        for key in node_resource_overrides(inherited, resources):
            refs.append(resources[key])
    banks: dict[str, FlowInterfaceMemoryBank] = {}
    for ref in refs:
        memory = await _resolve_memory_config(ref)
        if memory is None or memory.show_in_chat is False:
            continue
        if memory.namespace in banks:
            continue
        display = ref.name.strip() if isinstance(ref.name, str) and ref.name.strip() else memory.namespace
        banks[memory.namespace] = FlowInterfaceMemoryBank(namespace=memory.namespace, name=display)
    return list(banks.values())


async def _resolve_memory_config(ref: ResourceReference) -> AgentMemoryResourceConfig | None:
    if ref.is_inline:
        if ref.resource_type != ResourceType.AGENT_MEMORY or ref.config is None:
            return None
        return AgentMemoryResourceConfig.model_validate(dict(ref.config))
    if ref.resource_id is None:
        return None
    definition = await ResourceDefinition.get(
        ResourceDefinition.resource_row_id_for_active_company(ref.resource_id)
    )
    if definition is None or definition.resource_type != ResourceType.AGENT_MEMORY:
        return None
    merged = definition.config
    if ref.config:
        merged = merge_shared_definition_config_with_patch(
            ResourceType.AGENT_MEMORY, definition.config, ref.config
        )
    return AgentMemoryResourceConfig.model_validate(merged)


__all__ = ["scan_flow_memory_banks"]
