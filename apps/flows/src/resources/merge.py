"""Карты LLM-ресурсов flow/skill/node и типизированное слияние shared config + patch."""

from __future__ import annotations

import copy
from collections.abc import Callable, Mapping

from apps.flows.src.models import BranchConfig, FlowConfig, ResourceType
from apps.flows.src.models.enums import MergeMode
from apps.flows.src.models.rag_resource_bind import RagResourceBindParams, RagResourceBindPatch
from apps.flows.src.models.resource import (
    LLMResourceConfig,
    ResourceMapInput,
    ResourceReference,
    ResourceReferenceInput,
    parse_typed_resource_config,
)
from apps.flows.src.resources.json_merge import deep_merge
from apps.flows.src.resources.merge_llm import merge_llm_resource_config_with_patch
from core.llm_context import LLMContextPatch
from core.llm_context.merge import deep_merge_dict
from core.types import JsonObject, require_json_object


def branch_nodes(
    nodes: Mapping[str, JsonObject] | None,
    branch: BranchConfig | None,
) -> dict[str, JsonObject]:
    """The chat header and execution must see the same graph, including replaced nodes."""
    if branch is None or branch.nodes is None:
        return copy.deepcopy(dict(nodes or {}))
    if branch.nodes_mode == MergeMode.REPLACE:
        return copy.deepcopy(branch.nodes)
    result = copy.deepcopy(dict(nodes or {}))
    for key, patch in branch.nodes.items():
        result[key] = deep_merge(result[key], patch) if key in result else copy.deepcopy(patch)
    return result


def branch_inherits_resources(branch: BranchConfig | None) -> bool:
    return branch is None or branch.resources_mode == MergeMode.MERGE


def _resource_map_to_plain(ref_map: dict[str, ResourceReference] | None) -> ResourceMapInput:
    """ResourceReference и dict в плоский dict для ResourceResolver."""
    out: ResourceMapInput = {}
    for key, value in (ref_map or {}).items():
        out[key] = require_json_object(
            value.model_dump(mode="json", exclude_none=True),
            f"resources.{key}",
        )
    return out


def branch_resource_maps(
    config: FlowConfig, branch: BranchConfig | None,
) -> tuple[ResourceMapInput, ResourceMapInput | None]:
    base = _resource_map_to_plain(config.resources) if branch_inherits_resources(branch) else {}
    overrides = _resource_map_to_plain(branch.resources) if branch and branch.resources else None
    return base, overrides


def node_resource_overrides(
    inherited: Mapping[str, ResourceReferenceInput],
    resources: Mapping[str, ResourceReferenceInput],
) -> ResourceMapInput:
    """A pin named after its flow key selects that definition, never a second catalog row.

    Explicit definitions, catalog aliases and patched references remain node overrides.
    """
    result: ResourceMapInput = {}
    for key, raw in resources.items():
        ref = raw if isinstance(raw, ResourceReference) else ResourceReference.model_validate(raw)
        if key in inherited and ref.resource_id == key and ref.config is None:
            continue
        result[key] = raw
    return result


def merge_flow_skill_node_resource_maps(
    flow_resources: Mapping[str, ResourceReferenceInput] | None,
    skill_resources: Mapping[str, ResourceReferenceInput] | None,
    node_resources: Mapping[str, ResourceReferenceInput] | None,
) -> ResourceMapInput:
    """Parity с ResourceResolver.resolve_for_node: объединение словарей по ключам."""
    merged: ResourceMapInput = {}
    merged.update(flow_resources or {})
    merged.update(skill_resources or {})
    if node_resources:
        merged.update(node_resource_overrides(merged, node_resources))
    return merged


MergeConfigFn = Callable[[JsonObject, JsonObject], JsonObject]


def _llm_merge_config(base: JsonObject, patch: JsonObject) -> JsonObject:
    typed_base = LLMResourceConfig.model_validate(base)
    merged = merge_llm_resource_config_with_patch(typed_base, patch)
    return require_json_object(
        merged.model_dump(mode="json", exclude_none=False),
        "llm_resource.merge",
    )


def _llm_context_merge_config(base: JsonObject, patch: JsonObject) -> JsonObject:
    _ = LLMContextPatch.model_validate(base)
    _ = LLMContextPatch.model_validate(patch)
    merged = require_json_object(deep_merge_dict(base, patch), "llm_context_resource.merge")
    typed = LLMContextPatch.model_validate(merged)
    return require_json_object(
        typed.model_dump(mode="json", exclude_none=True),
        "llm_context_resource.typed_merge",
    )


def _rag_merge_config(base: JsonObject, patch: JsonObject) -> JsonObject:
    _ = RagResourceBindParams.model_validate(base)
    _ = RagResourceBindPatch.model_validate(patch)
    merged = require_json_object(deep_merge_dict(base, patch), "rag_resource.merge")
    patch_search_options = patch.get("search_options")
    if isinstance(patch_search_options, dict) and "channels" in patch_search_options:
        merged_search_options = require_json_object(
            merged["search_options"],
            "rag_resource.merge.search_options",
        )
        merged_search_options["channels"] = patch_search_options["channels"]
    typed = RagResourceBindParams.model_validate(merged)
    return require_json_object(
        typed.model_dump(mode="json", exclude_none=True),
        "rag_resource.typed_merge",
    )


MERGE_SHARED_CONFIG_BY_TYPE: dict[ResourceType, MergeConfigFn] = {
    ResourceType.LLM: _llm_merge_config,
    ResourceType.LLM_CONTEXT: _llm_context_merge_config,
    ResourceType.RAG: _rag_merge_config,
}


def merge_shared_definition_config_with_patch(
    resource_type: ResourceType,
    base_config: JsonObject,
    patch: JsonObject | None,
) -> JsonObject:
    """
    Сливает shared definition.config с ResourceReference.config (override).

    LLM — единственный runtime resource type. Code/files доступны sandbox-коду
    через capability-gateway/tools, а не через resources namespace.
    """
    if not patch:
        return dict(base_config)
    merger = MERGE_SHARED_CONFIG_BY_TYPE.get(resource_type)
    if merger is None:
        merged: JsonObject = {**base_config, **patch}
        _ = parse_typed_resource_config(resource_type, merged)
        return merged
    merged = merger(base_config, patch)
    _ = parse_typed_resource_config(resource_type, merged)
    return merged
