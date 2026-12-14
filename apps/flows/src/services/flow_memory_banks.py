"""Банки памяти flow для чата: скан ресурсов ветки, фильтр show_in_chat — мозг в шапке чата."""

from __future__ import annotations

from apps.flows.src.models import FlowConfig
from apps.flows.src.models.resource import (
    ResourceReference,
)
from apps.flows.src.resources.merge import (
    branch_inherits_resources,
    branch_nodes,
    node_resource_overrides,
)
from apps.flows.src.runtime.agent_memory_resource import resolve_memory_reference
from core.types import require_json_object
from core.ui_document.interface import FlowInterfaceMemoryBank


async def scan_flow_memory_banks(
    config: FlowConfig, branch_id: str
) -> list[FlowInterfaceMemoryBank]:
    """Собирает банки памяти ветки: union flow-ресурсов и ресурсов всех нод.

    Честный скан конфига, а не runtime-состояния: мозг виден в чате до первого
    обращения — пользователь знает, что агент помнит, с самого первого экрана.
    Банки с show_in_chat=False не показываются; дубликаты по namespace сливаются.
    """
    branch = config.branches.get(branch_id)
    inherited = dict(config.resources) if branch_inherits_resources(branch) else {}
    if branch is not None:
        inherited.update(branch.resources)
    refs = list(inherited.items())
    for node in branch_nodes(config.nodes, branch).values():
        raw = node.get("resources")
        if raw is None:
            continue
        resources = {
            key: ResourceReference.model_validate(value)
            for key, value in require_json_object(raw, "node.resources").items()
        }
        for key in node_resource_overrides(inherited, resources):
            refs.append((key, resources[key]))
    banks: dict[str, FlowInterfaceMemoryBank] = {}
    for key, ref in refs:
        memory = await resolve_memory_reference(key, ref)
        if memory is None or memory.show_in_chat is False:
            continue
        if memory.address in banks:
            continue
        display = (
            ref.name.strip() if isinstance(ref.name, str) and ref.name.strip() else memory.address
        )
        banks[memory.address] = FlowInterfaceMemoryBank(namespace=memory.address, name=display)
    return list(banks.values())


__all__ = ["scan_flow_memory_banks"]
