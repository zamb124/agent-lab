"""Слияние LLM-ресурса с настройками ветки или ноды."""

from __future__ import annotations

from apps.flows.src.models.node_config import NodeLLMConfig
from apps.flows.src.models.resource import LLMResourceConfig, LLMResourcePatch
from core.llm_context.merge import deep_merge_dict
from core.types import JsonObject


def _merge_llm_settings(
    base: LLMResourceConfig,
    patch: LLMResourcePatch,
) -> JsonObject:
    excluded = {"extra_request_body"}
    inherit = isinstance(patch, NodeLLMConfig) and patch.model_choice == "inherit"
    if isinstance(patch, NodeLLMConfig):
        excluded.add("llm_resource_key")
    if inherit:
        excluded.update(("provider", "model"))
    elif patch.provider is not None or patch.model is not None:
        if not patch.provider or not patch.provider.strip() or not patch.model or not patch.model.strip():
            raise ValueError("A model override requires both llm.provider and llm.model")

    provider_changed = not inherit and patch.provider is not None and patch.provider != base.provider
    if provider_changed and base.extra_request_body:
        raise ValueError("Cannot move request parameters to another provider. Select a separate LLM resource.")

    values: JsonObject = base.model_dump(exclude={"extra_request_body"})
    values.update(patch.model_dump(exclude_none=True, exclude=excluded))
    if base.extra_request_body is not None or patch.extra_request_body is not None:
        values["extra_request_body"] = deep_merge_dict(
            base.extra_request_body or {}, patch.extra_request_body or {},
        )
    return values


def merge_llm_resource_config_with_patch(
    base: LLMResourceConfig,
    patch_raw: JsonObject | None,
) -> LLMResourceConfig:
    if not patch_raw:
        return base
    patch = LLMResourcePatch.model_validate(patch_raw)
    return LLMResourceConfig.model_validate(_merge_llm_settings(base, patch))


def merge_llm_resource_into_node_config(
    base: LLMResourceConfig,
    patch: NodeLLMConfig,
) -> NodeLLMConfig:
    return NodeLLMConfig.model_validate(_merge_llm_settings(base, patch))
