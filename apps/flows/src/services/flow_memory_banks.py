"""Банки памяти flow для чата: скан ресурсов ветки, фильтр show_in_chat — мозг в шапке чата."""

from __future__ import annotations

from apps.flows.src.models import FlowConfig, ResourceType
from apps.flows.src.models.resource import (
    AgentMemoryResourceConfig,
    ResourceDefinition,
    ResourceReference,
)
from apps.flows.src.resources.merge import merge_shared_definition_config_with_patch
from core.ui_document.interface import FlowInterfaceMemoryBank


async def scan_flow_memory_banks(config: FlowConfig, branch_id: str) -> list[FlowInterfaceMemoryBank]:
    """Собирает банки памяти ветки: union flow-ресурсов и ресурсов всех нод.

    Честный скан конфига, а не runtime-состояния: мозг виден в чате до первого
    обращения — пользователь знает, что агент помнит, с самого первого экрана.
    Банки с show_in_chat=False не показываются; дубликаты по namespace сливаются.
    """
    refs: list[ResourceReference] = []
    flow_level = getattr(config, "resources", None) or {}
    refs.extend(_as_references(flow_level))
    # Базовый граф живёт в top-level nodes — именно там ресурсы нод в обычном случае;
    # branches — варианты-переопределения поверх, их ноды тоже сканируются.
    # Ноды на этом уровне — сырые конфиги (dict), а не типизированные модели.
    for node in (getattr(config, "nodes", None) or {}).values():
        refs.extend(_as_references(_node_resources(node)))
    branch = config.branches.get(branch_id)
    if branch is not None:
        for node in (branch.nodes or {}).values():
            refs.extend(_as_references(_node_resources(node)))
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



def _node_resources(node: object) -> dict:
    if isinstance(node, dict):
        raw = node.get("resources")
        return raw if isinstance(raw, dict) else {}
    raw = getattr(node, "resources", None)
    return raw if isinstance(raw, dict) else {}


def _as_references(resources: object) -> list[ResourceReference]:
    if not isinstance(resources, dict):
        return []
    out: list[ResourceReference] = []
    for raw in resources.values():
        try:
            ref = ResourceReference.model_validate(raw) if isinstance(raw, dict) else raw
        except Exception:
            continue
        if isinstance(ref, ResourceReference):
            out.append(ref)
    return out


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
