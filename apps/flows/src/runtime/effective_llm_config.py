"""Строгое company-aware разрешение LLM config для flows runtime."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

from apps.flows.src.models.node_config import NodeConfig, NodeLLMConfig, flow_model_choice
from core.ai.company_settings import (
    CUSTOM_PROVIDER_REF_PREFIX,
    LINNEX_LLM_PROVIDER,
)
from core.ai.company_settings.resolver import load_company_ai_providers, resolve_llm_fallback_models
from core.ai.llm_models_service import LLMModelsService
from core.ai.models import ResolvedAIModel
from core.ai.providers import LINNEX_LLM_AUTO_MODEL, AICapability, split_linnex_llms_model_ref
from core.ai.requirements import AISelection, LLMSelection
from core.ai.resolver import (
    COST_ORIGIN_COMPANY,
    COST_ORIGIN_PLATFORM,
    resolve_ai_model,
)
from core.llm_context.merge import deep_merge_dict
from core.models.billing_models import BillingCostOrigin
from core.types import JsonObject


@dataclass(frozen=True)
class EffectiveLLMConfig:
    """Итоговый LLM config и billing metadata, используемые flows runtime."""

    config: NodeLLMConfig
    capability: AICapability
    cost_origin: BillingCostOrigin
    billing_resource_name: str | None
    source: str


def llm_capability_from_node_config(node_config: NodeConfig | None) -> AICapability:
    cap_value = (
        node_config.llm_capability
        if node_config is not None and node_config.llm_capability
        else AICapability.LLM_CHAT.value
    )
    try:
        return AICapability(cap_value)
    except ValueError as exc:
        node_id = node_config.node_id if node_config is not None else "<unknown>"
        raise ValueError(f"LlmNode {node_id}: unknown llm_capability {cap_value!r}") from exc


def _base_config(node_config: NodeConfig | None) -> NodeLLMConfig:
    if node_config is not None and node_config.llm is not None:
        return node_config.llm
    return NodeLLMConfig()


def _resolved_config(
    base: NodeLLMConfig, resolved: ResolvedAIModel, *, source: str,
) -> EffectiveLLMConfig:
    """Выбранный источник задаёт транспорт и оплату. Резерв задаёт только автор шага."""
    if not resolved.provider or not resolved.model:
        raise ValueError(f"capability {resolved.capability.value}: {source} requires provider and model")
    if resolved.headers:
        raise ValueError("Router does not accept custom HTTP headers for LLM requests")
    if base.extra_request_body and not base.provider:
        raise ValueError("Select a provider before adding provider-specific request parameters")
    data = base.model_dump(mode="python", exclude_none=True)
    data.update(
        provider=resolved.provider,
        model=resolved.model,
        extra_request_body=deep_merge_dict(resolved.body, base.extra_request_body or {}) or None,
    )
    config = NodeLLMConfig.model_validate(data).with_connection(
        resolved.connection_id, base_url=resolved.base_url, folder_id=resolved.folder_id,
    )
    return EffectiveLLMConfig(
        config=config,
        capability=resolved.capability,
        cost_origin=resolved.cost_origin,
        billing_resource_name=resolved.billing_resource_name if resolved.cost_origin == COST_ORIGIN_COMPANY else None,
        source=source,
    )


_IMAGE_CAPABILITIES = frozenset({AICapability.IMAGE_GEN, AICapability.IMAGE_EDIT})
ImageNodeCall = Literal["generate", "edit"]


def image_node_call(capability: AICapability) -> ImageNodeCall:
    """Операция image-ноды. Файлы в state её не переключают."""
    if capability == AICapability.IMAGE_GEN:
        return "generate"
    if capability == AICapability.IMAGE_EDIT:
        return "edit"
    raise ValueError(f"capability {capability.value} is not an image node call")


def _explicit_free(
    base: NodeLLMConfig, capability: AICapability, node_id: str, *, source: str,
) -> EffectiveLLMConfig:
    """Bind the verified pool before company selection, without carrying a paid route into it."""
    if capability != AICapability.LLM_CHAT:
        raise ValueError(f"LlmNode {node_id}: explicit Free requires llm_chat")
    if base.has_connection_overrides:
        raise ValueError(f"LlmNode {node_id}: Free cannot use connection overrides")
    return EffectiveLLMConfig(
        config=base.model_copy(update={"provider": LINNEX_LLM_PROVIDER, "model": LINNEX_LLM_AUTO_MODEL}),
        capability=capability, cost_origin=COST_ORIGIN_PLATFORM, billing_resource_name=None, source=source,
    )


def _resolve_pin(
    base: NodeLLMConfig, capability: AICapability, node_id: str,
) -> EffectiveLLMConfig:
    if not base.provider or not base.model:
        kind = "image override" if capability in _IMAGE_CAPABILITIES else "model override"
        raise ValueError(f"LlmNode {node_id}: {kind} requires both llm.provider and llm.model")
    if base.provider == LINNEX_LLM_PROVIDER:
        if split_linnex_llms_model_ref(base.model) is None:
            raise ValueError(f"LlmNode {node_id}: linnex_llm requires free or a verified provider:model reference")
        if capability != AICapability.LLM_CHAT or base.has_connection_overrides:
            raise ValueError(f"LlmNode {node_id}: Free requires llm_chat without connection overrides")
    if base.provider.startswith(CUSTOM_PROVIDER_REF_PREFIX):
        try:
            resolved = resolve_ai_model(
                capability,
                selection=AISelection(provider=base.provider, model=base.model),
                include_platform_default=False,
            )
        except KeyError as exc:
            raise ValueError(
                f"LlmNode {node_id}: custom provider {base.provider!r} for model {base.model!r} not found"
            ) from exc
        if resolved is None:
            raise ValueError(f"LlmNode {node_id}: custom provider {base.provider!r} could not be resolved")
        return _resolved_config(base, resolved, source="flow_custom_provider_ref")
    return EffectiveLLMConfig(
        config=base,
        capability=capability,
        cost_origin=COST_ORIGIN_PLATFORM,
        billing_resource_name=None,
        source="flow_explicit_primary",
    )


async def resolve_effective_llm_config_for_node(
    node_config: NodeConfig | None,
    llm_selection: LLMSelection | None,
    *,
    llm_models_service: LLMModelsService,
) -> EffectiveLLMConfig:
    """Закрепление шага → разрешённый выбор диалога → компания → платформа.

    Ошибка проверки или исполнения выбранного источника не меняет приоритет.
    """
    primary = await _primary(node_config, llm_selection, llm_models_service=llm_models_service)
    config = primary.config
    if not config.fallback_models:
        return primary
    if primary.capability in _IMAGE_CAPABILITIES:
        raise ValueError("Image nodes do not support fallback_models")
    for fallback in config.fallback_models:
        if config.provider == LINNEX_LLM_PROVIDER and fallback.provider != LINNEX_LLM_PROVIDER:
            raise ValueError("Free requires a pinned free fallback")
        if fallback.provider == LINNEX_LLM_PROVIDER and (
            split_linnex_llms_model_ref(fallback.model) is None or fallback.has_connection_overrides
        ):
            raise ValueError("Free fallback requires a specific verified model without connection overrides")
    fallbacks = resolve_llm_fallback_models(
        load_company_ai_providers(), primary.capability, primary_origin=primary.cost_origin,
        fallback_models=config.fallback_models,
    )
    return replace(primary, config=config.model_copy(update={"fallback_models": list(fallbacks or ())}))


async def _primary(
    node_config: NodeConfig | None, llm_selection: LLMSelection | None, *, llm_models_service: LLMModelsService,
) -> EffectiveLLMConfig:
    capability = llm_capability_from_node_config(node_config)
    base = _base_config(node_config)
    node_id = node_config.node_id if node_config is not None else "<unknown>"
    if (
        llm_selection is not None
        and node_config is not None
        and base.allows_chat_model_selection(node_type=node_config.node_type, capability=capability)
    ):
        choice = flow_model_choice(llm_selection.provider, llm_selection.model)
        await llm_models_service.require_company_catalog_model(
            capability, llm_selection.provider, llm_selection.model,
        )
        if choice == "free":
            return _explicit_free(base, capability, node_id, source="user_selection")
        selected = resolve_ai_model(
            capability,
            selection=AISelection(provider=llm_selection.provider, model=llm_selection.model),
            include_platform_default=False,
        )
        if selected is None:
            raise ValueError(f"LlmNode {node_id}: selected model could not be resolved")
        return _resolved_config(base, selected, source="user_selection")

    return resolve_node_model(base, capability, node_id)


def resolve_node_model(base: NodeLLMConfig, capability: AICapability, node_id: str) -> EffectiveLLMConfig:
    """Resolve a step without participant selection. A missing pin never inherits a different model."""
    if base.model_choice == "free":
        return _explicit_free(base, capability, node_id, source="flow_explicit_primary")
    if base.model_choice != "inherit":
        return _resolve_pin(base, capability, node_id)
    company = resolve_ai_model(capability, include_platform_default=False, include_company_fallbacks=False)
    if company is not None:
        return _resolved_config(base, company, source="company_capability")
    platform = resolve_ai_model(capability, include_platform_default=True, include_company_fallbacks=False)
    if platform is None:
        raise ValueError(f"LlmNode {node_id}: no platform default for capability={capability.value}")
    return _resolved_config(base, platform, source="platform_default")


def resolved_image_model(effective: EffectiveLLMConfig) -> ResolvedAIModel:
    """Модель, которую image-нода уже выбрала: нода, консоль или платформа."""
    if effective.capability not in _IMAGE_CAPABILITIES:
        raise ValueError(
            f"resolved_image_model requires image capability, got {effective.capability.value}"
        )
    provider = effective.config.provider
    model = effective.config.model
    if provider is None or model is None:
        raise ValueError(
            f"capability {effective.capability.value}: resolved image provider and model are required"
        )
    if effective.cost_origin == "company":
        cost_origin = "company"
    elif effective.cost_origin == "platform":
        cost_origin = "platform"
    else:
        raise ValueError(
            f"capability {effective.capability.value}: cost_origin {effective.cost_origin!r} is unknown"
        )
    body: JsonObject = dict(effective.config.extra_request_body or {})
    return ResolvedAIModel(
        capability=effective.capability,
        provider=provider,
        model=model,
        connection_id=effective.config.connection_id,
        base_url=effective.config.base_url,
        folder_id=effective.config.folder_id,
        body=body,
        cost_origin=cost_origin,
    )


__all__ = [
    "EffectiveLLMConfig",
    "llm_capability_from_node_config",
    "image_node_call",
    "resolve_effective_llm_config_for_node",
    "resolved_image_model",
]
