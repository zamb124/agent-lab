"""Разрешение LLM context resources в runtime."""

from __future__ import annotations

from collections.abc import Mapping

from apps.flows.src.models import ResourceType
from apps.flows.src.models.resource import (
    ResourceDefinition,
    ResourceReference,
    ResourceReferenceInput,
)
from apps.flows.src.resources.merge import (
    merge_flow_skill_node_resource_maps,
    merge_shared_definition_config_with_patch,
)
from core.config import get_settings
from core.identity.employee_turn import EMPLOYEE_CALL_PREFIX
from core.identity.flow_employee import is_flow_employee_user_id
from core.llm_context import (
    LLMContextConfig,
    LLMContextPatch,
    LLMContextProfile,
)
from core.llm_context.resolver import (
    resolve_company_llm_context_patch,
    resolve_llm_context_policy,
)
from core.types import JsonObject


async def infer_unique_llm_context_resource_key_from_merged_maps(
    *,
    flow_resources: Mapping[str, ResourceReferenceInput],
    skill_resources: Mapping[str, ResourceReferenceInput] | None,
    node_resources_raw: Mapping[str, ResourceReferenceInput],
) -> str | None:
    """
    Выводит context resource только если в объединённой карте flow/skill/node ровно один.

    Аналогично выводу LLM resource: ноль или несколько context resources — «нет неявного
    выбора»; авторы уточняют через ``llm_context_resource_key``.
    """
    merged = merge_flow_skill_node_resource_maps(
        flow_resources, skill_resources, node_resources_raw
    )
    context_keys: list[str] = []
    for key, ref_raw in merged.items():
        ref = ResourceReference.model_validate(ref_raw) if isinstance(ref_raw, dict) else ref_raw
        if ref.is_inline:
            if ref.resource_type == ResourceType.LLM_CONTEXT:
                context_keys.append(key)
            continue
        resource_id = ref.resource_id
        if resource_id is None:
            raise ValueError(f"Resource '{key}': shared reference without resource_id")
        definition = await ResourceDefinition.get(
            ResourceDefinition.resource_row_id_for_active_company(resource_id)
        )
        if definition is not None and definition.resource_type == ResourceType.LLM_CONTEXT:
            context_keys.append(key)
    if len(context_keys) != 1:
        return None
    return context_keys[0]


async def resolve_llm_context_resource_patch(
    *,
    llm_context_resource_key: str | None,
    flow_resources: Mapping[str, ResourceReferenceInput],
    skill_resources: Mapping[str, ResourceReferenceInput] | None,
    node_resources_raw: Mapping[str, ResourceReferenceInput],
) -> LLMContextPatch | None:
    """Разрешает patch слоя resource для иерархии platform context."""
    key = str(llm_context_resource_key or "").strip()
    if not key:
        inferred = await infer_unique_llm_context_resource_key_from_merged_maps(
            flow_resources=flow_resources,
            skill_resources=skill_resources,
            node_resources_raw=node_resources_raw,
        )
        if inferred is None:
            return None
        key = inferred

    merged = merge_flow_skill_node_resource_maps(
        flow_resources, skill_resources, node_resources_raw
    )
    if key not in merged:
        raise ValueError(f"llm_context_resource_key '{key}' is missing from flow/skill/node resources")

    ref_raw = merged[key]
    ref = ResourceReference.model_validate(ref_raw) if isinstance(ref_raw, dict) else ref_raw

    if ref.is_inline:
        if ref.resource_type != ResourceType.LLM_CONTEXT:
            raise ValueError(
                f"Resource '{key}': expected resource_type llm_context, got {ref.resource_type!r}"
            )
        if ref.config is None:
            raise ValueError(f"Resource '{key}': inline LLM context without config")
        return LLMContextPatch.model_validate(ref.config)

    resource_id = ref.resource_id
    if resource_id is None:
        raise ValueError(f"Resource '{key}': shared reference without resource_id")
    definition = await ResourceDefinition.get(
        ResourceDefinition.resource_row_id_for_active_company(resource_id)
    )
    if definition is None:
        raise ValueError(f"Shared resource '{resource_id}' not found in the database")
    if definition.resource_type != ResourceType.LLM_CONTEXT:
        raise ValueError(
            f"Resource '{key}': shared '{resource_id}' is not LLM context, got {definition.resource_type!r}"
        )
    merged_config = definition.config
    if ref.config:
        merged_config = merge_shared_definition_config_with_patch(
            ResourceType.LLM_CONTEXT,
            definition.config,
            ref.config,
        )
    return LLMContextPatch.model_validate(merged_config)


def is_employee_meeting(context_id: str, actor_id: str) -> bool:
    return context_id.startswith(EMPLOYEE_CALL_PREFIX) and is_flow_employee_user_id(actor_id)


async def resolve_llm_context_policy_for_runtime(
    *,
    llm_context_resource_key: str | None,
    flow_resources: Mapping[str, ResourceReferenceInput],
    skill_resources: Mapping[str, ResourceReferenceInput] | None,
    node_resources_raw: Mapping[str, ResourceReferenceInput],
    node: LLMContextPatch | JsonObject | None = None,
    call: LLMContextPatch | JsonObject | None = None,
    company: LLMContextPatch | JsonObject | None = None,
    config: LLMContextConfig | None = None,
    flow_id: str | None = None,
    employee_meeting: bool = False,
) -> LLMContextProfile:
    """Разрешает platform -> company -> resource -> node -> inline call для flow runtime."""
    resource = await resolve_llm_context_resource_patch(
        llm_context_resource_key=llm_context_resource_key,
        flow_resources=flow_resources,
        skill_resources=skill_resources,
        node_resources_raw=node_resources_raw,
    )
    company_patch = company if company is not None else resolve_company_llm_context_patch()
    effective = config or get_settings().llm_context
    # Change only the default. Explicit company/resource/node policy always wins.
    if employee_meeting and effective.default_profile == "off" and not _has_agent_memory_resource(
        flow_resources, skill_resources, node_resources_raw
    ):
        effective = effective.model_copy(update={"default_profile": "compact"})
    policy = resolve_llm_context_policy(
        config=effective,
        company=company_patch, flow_id=flow_id,
        resource=resource,
        node=node,
        call=call,
    )
    if policy.mode == "off" and _has_agent_memory_resource(
        flow_resources, skill_resources, node_resources_raw
    ):
        # Прикреплённый agent_memory ресурс — явный opt-in контекстного слоя:
        # платформенный default_profile="off" не имеет права молча выключать память,
        # которую пользователь явно подключил к ноде. Явный mode="off" в node/call
        # патче — противоречивая конфигурация и обязана падать громко, а не молчать.
        if _patch_sets_mode_off(node) or _patch_sets_mode_off(call):
            raise ValueError(
                "agent_memory resource contradicts explicit llm_context mode=off: " +
                "remove the memory resource or drop mode=off"
            )
        elevated = effective.model_copy(update={"default_profile": "standard"})
        policy = resolve_llm_context_policy(
            config=elevated,
            company=company_patch, flow_id=flow_id,
            resource=resource,
            node=node,
            call=call,
        )
    return policy


def _has_agent_memory_resource(
    flow_resources: Mapping[str, ResourceReferenceInput],
    skill_resources: Mapping[str, ResourceReferenceInput] | None,
    node_resources_raw: Mapping[str, ResourceReferenceInput],
) -> bool:
    merged = merge_flow_skill_node_resource_maps(flow_resources, skill_resources, node_resources_raw)
    for ref_raw in merged.values():
        resource_type = ref_raw.get("resource_type") if isinstance(ref_raw, Mapping) else ref_raw.resource_type
        # ResourceType — str-enum: равенство покрывает typed refs (enum) и сырые dict (str);
        # str(enum) неприменим — он даёт имя члена ("ResourceType.AGENT_MEMORY"), а не значение
        if resource_type is not None and resource_type == ResourceType.AGENT_MEMORY:
            return True
    return False


def _patch_sets_mode_off(patch: LLMContextPatch | JsonObject | None) -> bool:
    if patch is None:
        return False
    raw = patch if isinstance(patch, dict) else patch.model_dump(mode="python", exclude_none=True)
    return raw.get("mode") == "off"


__all__ = [
    "infer_unique_llm_context_resource_key_from_merged_maps",
    "resolve_llm_context_policy_for_runtime",
    "resolve_llm_context_resource_patch",
]
