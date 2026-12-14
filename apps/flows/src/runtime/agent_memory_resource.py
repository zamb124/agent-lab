"""Разрешение agent_memory resource в runtime: имя пространства памяти после склейки слоёв."""

from __future__ import annotations

from collections.abc import Mapping

from apps.flows.src.models import ResourceType
from apps.flows.src.models.resource import (
    AgentMemoryResourceConfig,
    MemoryResourceConfig,
    ResourceDefinition,
    ResourceReference,
    ResourceReferenceInput,
    parse_memory_config,
)
from apps.flows.src.resources.merge import (
    merge_flow_skill_node_resource_maps,
    merge_shared_definition_config_with_patch,
)


async def resolve_agent_memory_settings_for_runtime(
    *,
    flow_resources: Mapping[str, ResourceReferenceInput],
    skill_resources: Mapping[str, ResourceReferenceInput] | None,
    node_resources_raw: Mapping[str, ResourceReferenceInput],
) -> list[MemoryResourceConfig] | None:
    """Настройки всех agent_memory ресурсов склеенной карты — по одному на namespace.

    Ноль ресурсов — None. Несколько банков — законно: recall веером во все,
    retain — в единственный capture_enabled банк (несколько capture — ошибка).
    """
    merged = merge_flow_skill_node_resource_maps(
        flow_resources, skill_resources, node_resources_raw
    )
    configs: list[MemoryResourceConfig] = []
    seen: dict[str, MemoryResourceConfig] = {}
    for key, ref_raw in merged.items():
        ref = ResourceReference.model_validate(ref_raw) if isinstance(ref_raw, dict) else ref_raw
        config = await resolve_memory_reference(key, ref)
        if config is None:
            continue
        if config.address.strip() == "":
            raise ValueError(f"agent_memory resource '{key}' requires non-empty namespace")
        if config.address in seen:
            if seen[config.address] != config:
                raise ValueError(f"Conflicting agent_memory settings for {config.address}")
            continue
        seen[config.address] = config
        configs.append(config)
    if len(configs) == 0:
        return None
    # Мультибанк — норма: recall идёт веером во все банки, а вот автоматический
    # retain обязан иметь ровно один адресат — иначе граница записи неопределённа.
    capture_banks = [
        c.namespace
        for c in configs
        if isinstance(c, AgentMemoryResourceConfig) and c.capture_enabled
    ]
    if len(capture_banks) > 1:
        raise ValueError(
            "multiple capture-enabled agent_memory banks: " + ", ".join(sorted(capture_banks))
        )
    return configs


async def resolve_memory_reference(key: str, ref: ResourceReference) -> MemoryResourceConfig | None:
    if ref.is_inline:
        if ref.resource_type != ResourceType.AGENT_MEMORY:
            return None
        if ref.config is None:
            raise ValueError(f"agent_memory resource '{key}' without config")
        return parse_memory_config(dict(ref.config))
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
    return parse_memory_config(merged_config)


__all__ = ["resolve_memory_reference", "resolve_agent_memory_settings_for_runtime"]
