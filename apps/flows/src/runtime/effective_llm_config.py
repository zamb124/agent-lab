"""Строгое company-aware разрешение LLM config для flows runtime."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from apps.flows.src.models.node_config import NodeConfig, NodeLLMConfig
from core.ai.company_settings import (
    CUSTOM_PROVIDER_REF_PREFIX,
    LINNEX_LLM_AUTO_MODEL,
    LINNEX_LLM_PROVIDER,
)
from core.ai.llm_config import LLMCallConfig
from core.ai.llm_models_service import LLMModelsService
from core.ai.models import ResolvedAIModel
from core.ai.providers import AICapability, split_linnex_llms_model_ref
from core.ai.requirements import AISelection, LLMSelection
from core.ai.resolver import (
    COST_ORIGIN_COMPANY,
    COST_ORIGIN_PLATFORM,
    resolve_ai_model,
)
from core.types import JsonObject


@dataclass(frozen=True)
class EffectiveLLMConfig:
    """Итоговый LLM config и billing metadata, используемые flows runtime."""

    config: NodeLLMConfig
    capability: AICapability
    cost_origin: str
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
    """Транспорт, оплата и запасные модели принадлежат выбранному источнику."""
    if not resolved.provider or not resolved.model:
        raise ValueError(f"capability {resolved.capability.value}: {source} requires provider and model")
    data = base.model_dump(mode="python", exclude_none=True)
    data.update(
        provider=resolved.provider,
        model=resolved.model,
        api_key=resolved.api_key,
        base_url=resolved.base_url,
        folder_id=resolved.folder_id or (base.folder_id if source == "flow_custom_provider_ref" else None),
        extra_request_headers=dict(resolved.headers) or None,
        extra_request_body=dict(resolved.body) or None,
        fallback_models=list(resolved.fallback_models) or None,
    )
    config = NodeLLMConfig.model_validate(data)
    return EffectiveLLMConfig(
        config=config,
        capability=resolved.capability,
        cost_origin=resolved.cost_origin,
        billing_resource_name=(
            resolved.billing_resource_name
            if resolved.cost_origin == COST_ORIGIN_COMPANY
            else _fallback_models_billing_resource(config.fallback_models)
        ),
        source=source,
    )


def _reject_node_fallbacks(
    node_config: NodeConfig | None,
    base: NodeLLMConfig,
) -> None:
    if not base.fallback_models:
        return
    node_id = node_config.node_id if node_config is not None else "<unknown>"
    message = (
        f"LlmNode {node_id}: llm.fallback_models в flow/node/resource config запрещены "
        + "для runtime. Настройте fallback policy в /settings -> AI providers для нужной capability."
    )
    raise ValueError(message)


def _fallback_models_billing_resource(
    fallback_models: list[LLMCallConfig] | None,
) -> str | None:
    if not fallback_models:
        return None
    return "llm:company_fallback_policy"


_IMAGE_CAPABILITIES = frozenset({AICapability.IMAGE_GEN, AICapability.IMAGE_EDIT})
ImageNodeCall = Literal["generate", "edit"]


def image_node_call(capability: AICapability) -> ImageNodeCall:
    """Операция image-ноды. Файлы в state её не переключают."""
    if capability == AICapability.IMAGE_GEN:
        return "generate"
    if capability == AICapability.IMAGE_EDIT:
        return "edit"
    raise ValueError(f"capability {capability.value} is not an image node call")


def _resolve_pin(
    base: NodeLLMConfig, capability: AICapability, node_id: str,
) -> EffectiveLLMConfig:
    if not base.provider or not base.model:
        kind = "image override" if capability in _IMAGE_CAPABILITIES else "model override"
        raise ValueError(f"LlmNode {node_id}: {kind} requires both llm.provider and llm.model")
    if base.provider == LINNEX_LLM_PROVIDER and split_linnex_llms_model_ref(base.model) is None:
        raise ValueError(f"LlmNode {node_id}: linnex_llm requires auto or a provider:model reference")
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
    capability = llm_capability_from_node_config(node_config)
    base = _base_config(node_config)
    _reject_node_fallbacks(node_config, base)
    node_id = node_config.node_id if node_config is not None else "<unknown>"
    if not base.automatic_model:
        return _resolve_pin(base, capability, node_id)

    if (
        llm_selection is not None
        and node_config is not None
        and base.allows_chat_model_selection(node_type=node_config.node_type, capability=capability)
        and (llm_selection.provider, llm_selection.model) != (LINNEX_LLM_PROVIDER, LINNEX_LLM_AUTO_MODEL)
    ):
        await llm_models_service.require_company_catalog_model(
            capability, llm_selection.provider, llm_selection.model,
        )
        selected = resolve_ai_model(
            capability,
            selection=AISelection(provider=llm_selection.provider, model=llm_selection.model),
            include_platform_default=False,
        )
        if selected is None:
            raise ValueError(f"LlmNode {node_id}: selected model could not be resolved")
        return _resolved_config(base, selected, source="user_selection")

    company = resolve_ai_model(capability, include_platform_default=False)
    if company is not None:
        return _resolved_config(base, company, source="company_capability")
    platform = resolve_ai_model(capability, include_platform_default=True)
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
    headers: JsonObject = {}
    for header_name, header_value in (effective.config.extra_request_headers or {}).items():
        headers[header_name] = header_value
    body: JsonObject = dict(effective.config.extra_request_body or {})
    return ResolvedAIModel(
        capability=effective.capability,
        provider=provider,
        model=model,
        api_key=effective.config.api_key,
        base_url=effective.config.base_url,
        folder_id=effective.config.folder_id,
        headers=headers,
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
