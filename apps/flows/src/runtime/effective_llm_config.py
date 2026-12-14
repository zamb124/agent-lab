"""Строгое company-aware разрешение LLM config для flows runtime."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from apps.flows.src.models.node_config import NodeConfig, NodeLLMConfig, allows_chat_model_selection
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

_COMPANY_CONTROLLED_FIELDS = {
    "provider",
    "model",
    "api_key",
    "base_url",
    "folder_id",
    "fallback_models",
    "extra_request_headers",
    "extra_request_body",
}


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


def _apply_resolved_company_llm(
    base: NodeLLMConfig,
    resolved: ResolvedAIModel,
) -> NodeLLMConfig:
    if resolved.model is None:
        raise ValueError(f"capability {resolved.capability.value}: resolved LLM model is empty")
    data = base.model_dump(mode="python", exclude_none=True)
    for field in _COMPANY_CONTROLLED_FIELDS:
        data.pop(field, None)
    data.update(
        {
            "provider": resolved.provider,
            "model": resolved.model,
            "api_key": resolved.api_key,
            "base_url": resolved.base_url,
            "folder_id": resolved.folder_id,
            "extra_request_headers": dict(resolved.headers) or None,
            "extra_request_body": dict(resolved.body) or None,
            "fallback_models": list(resolved.fallback_models) or None,
        }
    )
    return NodeLLMConfig.model_validate(data)


def _apply_resolved_custom_llm(
    base: NodeLLMConfig,
    resolved: ResolvedAIModel,
) -> NodeLLMConfig:
    if resolved.model is None:
        raise ValueError(
            f"capability {resolved.capability.value}: resolved custom LLM model is empty"
        )
    data = base.model_dump(mode="python", exclude_none=True)
    data.update(
        {
            "provider": resolved.provider,
            "model": resolved.model,
            "api_key": resolved.api_key,
            "base_url": resolved.base_url,
            "folder_id": resolved.folder_id or base.folder_id,
            "extra_request_headers": dict(resolved.headers) or None,
            "extra_request_body": dict(resolved.body) or None,
        }
    )
    return NodeLLMConfig.model_validate(data)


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


def _validate_explicit_primary(
    node_config: NodeConfig | None,
    base: NodeLLMConfig,
    capability: AICapability,
) -> None:
    if base.provider == LINNEX_LLM_PROVIDER:
        if (
            base.model not in (None, LINNEX_LLM_AUTO_MODEL)
            and split_linnex_llms_model_ref(base.model) is None
        ):
            raise ValueError(
                f"capability {capability.value}: provider=linnex_llm supports "
                + "model='auto' or a provider-prefixed free-pool model '<provider>:<model_id>'"
            )
        return
    if base.provider is None or base.model is None:
        node_id = node_config.node_id if node_config is not None else "<unknown>"
        message = (
            f"LlmNode {node_id}: нет company override для capability={capability.value}, "
            + "поэтому llm.provider и llm.model должны быть заданы явно. "
            + "Скрытый fallback на settings.llm.default_model запрещён."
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


def _image_node_names_a_model(base: NodeLLMConfig) -> bool:
    return base.provider is not None or base.model is not None


def _resolve_image_effective(
    node_config: NodeConfig | None,
    base: NodeLLMConfig,
    capability: AICapability,
) -> EffectiveLLMConfig:
    """Нода с provider и model перекрывает консоль. Пустая нода берёт консоль, затем платформу."""
    if _image_node_names_a_model(base):
        if base.provider is None or base.model is None:
            node_id = node_config.node_id if node_config is not None else "<unknown>"
            raise ValueError(
                f"LlmNode {node_id}: image override requires both llm.provider and llm.model"
            )
        _reject_node_fallbacks(node_config, base)
        if base.provider.startswith(CUSTOM_PROVIDER_REF_PREFIX):
            resolved_custom = resolve_ai_model(
                capability,
                selection=AISelection(provider=base.provider, model=base.model),
                include_platform_default=False,
            )
            if resolved_custom is None:
                raise ValueError(
                    f"capability {capability.value}: custom provider {base.provider!r} "
                    + "could not be resolved"
                )
            return EffectiveLLMConfig(
                config=_apply_resolved_custom_llm(base, resolved_custom),
                capability=capability,
                cost_origin=resolved_custom.cost_origin,
                billing_resource_name=resolved_custom.billing_resource_name,
                source="flow_custom_provider_ref",
            )
        return EffectiveLLMConfig(
            config=base,
            capability=capability,
            cost_origin=COST_ORIGIN_PLATFORM,
            billing_resource_name=None,
            source="flow_explicit_primary",
        )

    resolved_company = resolve_ai_model(capability, include_platform_default=False)
    if resolved_company is not None:
        return EffectiveLLMConfig(
            config=_apply_resolved_company_llm(base, resolved_company),
            capability=capability,
            cost_origin=resolved_company.cost_origin,
            billing_resource_name=(
                resolved_company.billing_resource_name
                if resolved_company.cost_origin == COST_ORIGIN_COMPANY
                else None
            ),
            source="company_capability",
        )

    resolved_platform = resolve_ai_model(capability, include_platform_default=True)
    if (
        resolved_platform is None
        or resolved_platform.provider is None
        or resolved_platform.model is None
    ):
        node_id = node_config.node_id if node_config is not None else "<unknown>"
        raise ValueError(
            f"LlmNode {node_id}: no company override and no platform default "
            + f"for capability={capability.value}"
        )
    return EffectiveLLMConfig(
        config=_apply_resolved_company_llm(base, resolved_platform),
        capability=capability,
        cost_origin=resolved_platform.cost_origin,
        billing_resource_name=None,
        source="platform_default",
    )


async def _resolve_user_selection(
    base: NodeLLMConfig,
    capability: AICapability,
    llm_selection: LLMSelection,
    llm_models_service: LLMModelsService,
) -> EffectiveLLMConfig:
    await llm_models_service.require_company_catalog_model(
        capability,
        llm_selection.provider,
        llm_selection.model,
    )
    resolved = resolve_ai_model(
        capability,
        selection=AISelection(provider=llm_selection.provider, model=llm_selection.model),
        include_platform_default=False,
    )
    if resolved is None:
        raise ValueError(
            f"capability {capability.value}: selected model "
            + f"{llm_selection.provider}:{llm_selection.model} could not be resolved"
        )
    return EffectiveLLMConfig(
        config=_apply_resolved_company_llm(base, resolved),
        capability=capability,
        cost_origin=resolved.cost_origin,
        billing_resource_name=(
            resolved.billing_resource_name if resolved.cost_origin == COST_ORIGIN_COMPANY else None
        ),
        source="user_selection",
    )


async def resolve_effective_llm_config_for_node(
    node_config: NodeConfig | None,
    llm_selection: LLMSelection | None,
    *,
    llm_models_service: LLMModelsService,
) -> EffectiveLLMConfig:
    """Разрешает единственный LLM config, который flows runtime может исполнять.

    Только для разрешивших выбор разговорных нод модель диалога побеждает
    company override и ноду; пара обязана быть в каталоге компании для capability
    ноды. Без выбора company override побеждает, поля ноды его не перекрывают;
    без company override provider и model ноды обязательны.

    image_gen и image_edit выбор пользователя не читают: явные provider и model ноды
    перекрывают консоль, пустая нода берёт company override, затем платформенный
    image_gen.model.
    """
    capability = llm_capability_from_node_config(node_config)
    base = _base_config(node_config)
    if capability in _IMAGE_CAPABILITIES:
        return _resolve_image_effective(node_config, base, capability)

    if llm_selection is not None and node_config is not None and allows_chat_model_selection(node_config):
        return await _resolve_user_selection(base, capability, llm_selection, llm_models_service)

    resolved_company = resolve_ai_model(capability, include_platform_default=False)
    if resolved_company is not None:
        effective = _apply_resolved_company_llm(base, resolved_company)
        return EffectiveLLMConfig(
            config=effective,
            capability=capability,
            cost_origin=resolved_company.cost_origin,
            billing_resource_name=(
                resolved_company.billing_resource_name
                if resolved_company.cost_origin == COST_ORIGIN_COMPANY
                else _fallback_models_billing_resource(effective.fallback_models)
            ),
            source="company_capability",
        )

    _reject_node_fallbacks(node_config, base)
    _validate_explicit_primary(node_config, base, capability)

    if base.provider and base.provider.startswith(CUSTOM_PROVIDER_REF_PREFIX):
        resolved_custom = resolve_ai_model(
            capability,
            selection=AISelection(provider=base.provider, model=base.model),
            include_platform_default=False,
        )
        if resolved_custom is None:
            raise ValueError(
                f"capability {capability.value}: custom provider {base.provider!r} could not be resolved"
            )
        return EffectiveLLMConfig(
            config=_apply_resolved_custom_llm(base, resolved_custom),
            capability=capability,
            cost_origin=resolved_custom.cost_origin,
            billing_resource_name=resolved_custom.billing_resource_name,
            source="flow_custom_provider_ref",
        )

    return EffectiveLLMConfig(
        config=base,
        capability=capability,
        cost_origin=COST_ORIGIN_PLATFORM,
        billing_resource_name=None,
        source="flow_explicit_primary",
    )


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
