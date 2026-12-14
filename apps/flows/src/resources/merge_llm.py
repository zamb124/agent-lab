"""Слияние LLM-ресурса с настройками ветки или ноды."""

from __future__ import annotations

from apps.flows.src.models.node_config import NodeLLMConfig
from apps.flows.src.models.resource import LLMResourceConfig, LLMResourcePatch
from core.llm_context.merge import deep_merge_dict
from core.types import JsonObject


def _merge_llm_settings(
    base: LLMResourceConfig,
    patch: LLMResourcePatch | NodeLLMConfig,
) -> JsonObject:
    excluded = {"extra_request_body", "extra_request_headers"}
    if isinstance(patch, NodeLLMConfig):
        excluded.add("llm_resource_key")
        if patch.automatic_model:
            excluded.update(("provider", "model"))

    values: JsonObject = base.model_dump(exclude={"extra_request_body", "extra_request_headers"})
    values.update(patch.model_dump(exclude_none=True, exclude=excluded))
    if base.extra_request_body is not None or patch.extra_request_body is not None:
        values["extra_request_body"] = deep_merge_dict(
            base.extra_request_body or {}, patch.extra_request_body or {},
        )
    if base.extra_request_headers is not None or patch.extra_request_headers is not None:
        values["extra_request_headers"] = {
            **(base.extra_request_headers or {}),
            **(patch.extra_request_headers or {}),
        }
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
