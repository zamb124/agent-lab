"""Разрешение agent_memory resource в runtime: имя пространства памяти после склейки слоёв."""

from __future__ import annotations

from collections.abc import Mapping

from apps.flows.src.models import ResourceType
from apps.flows.src.models.resource import (
    AgentMemoryResourceConfig,
    ResourceDefinition,
    ResourceReference,
    ResourceReferenceInput,
)
from apps.flows.src.resources.merge import (
    merge_flow_skill_node_resource_maps,
    merge_shared_definition_config_with_patch,
)
from core.types import JsonObject


async def resolve_agent_memory_namespace_for_runtime(
    *,
    flow_resources: Mapping[str, ResourceReferenceInput],
    skill_resources: Mapping[str, ResourceReferenceInput] | None,
    node_resources_raw: Mapping[str, ResourceReferenceInput],
) -> str | None:
    """Возвращает Namespace.name из единственного agent_memory ресурса склеенной карты.

    Ноль ресурсов — None (память у ноды не настроена). Два и более — ошибка:
    граница памяти одна, иначе вызов не имеет имени пространства.
    """
    merged = merge_flow_skill_node_resource_maps(
        flow_resources, skill_resources, node_resources_raw
    )
    namespaces: list[str] = []
    for key, ref_raw in merged.items():
        ref = ResourceReference.model_validate(ref_raw) if isinstance(ref_raw, dict) else ref_raw
        config = await _agent_memory_config(key, ref)
        if config is None:
            continue
        namespace = str(config.get("namespace") or "").strip()
        if namespace == "":
            raise ValueError(f"agent_memory resource '{key}' requires non-empty namespace")
        namespaces.append(namespace)
    if len(namespaces) == 0:
        return None
    unique = list(dict.fromkeys(namespaces))
    if len(unique) > 1:
        raise ValueError(
            "multiple agent_memory resources after merge: " + ", ".join(sorted(unique))
        )
    return unique[0]


async def _agent_memory_config(key: str, ref: ResourceReference) -> JsonObject | None:
    if ref.is_inline:
        if ref.resource_type != ResourceType.AGENT_MEMORY:
            return None
        if ref.config is None:
            raise ValueError(f"agent_memory resource '{key}' without config")
        return dict(ref.config)
    resource_id = ref.resource_id
    if resource_id is None:
        raise ValueError(f"Resource '{key}': shared reference without resource_id")
    definition = await ResourceDefinition.get(
        ResourceDefinition.resource_row_id_for_active_company(resource_id)
    )
    if definition is None or definition.resource_type != ResourceType.AGENT_MEMORY:
        return None
    merged_config = definition.config
    if ref.config:
        merged_config = merge_shared_definition_config_with_patch(
            ResourceType.AGENT_MEMORY,
            definition.config,
            ref.config,
        )
    typed = AgentMemoryResourceConfig.model_validate(merged_config)
    return typed.model_dump(mode="json")


__all__ = ["resolve_agent_memory_namespace_for_runtime"]
