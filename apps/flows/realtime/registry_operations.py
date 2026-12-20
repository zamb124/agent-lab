"""LLM catalog registry: один `op_*` на verb для REST и WS RPC."""

from __future__ import annotations

from apps.flows.di import Di
from apps.flows.realtime.operations import (
    require_company_member,
)
from apps.flows.src.models.registry_contracts import (
    RegistryCatalogPayload,
    RegistryProviderGroup,
    RegistryProviderOption,
    RegistryProvidersPayload,
)
from core.ai.company_settings import (
    CUSTOM_PROVIDER_REF_PREFIX,
    CompanyCustomOpenAICompatibleProvider,
)
from core.ai.providers import LINNEX_LLM_PROVIDER, AICapability
from core.models.identity_models import User
from core.pagination import ListResponse
from core.platform_brand.resolver import (
    resolve_brand_or_primary,
    resolve_context_host,
)
from core.types import JsonObject
from core.websocket import (
    raise_invalid,
)

_LLM_CAPABILITY_VALUES = {
    AICapability.LLM_CHAT.value,
    AICapability.LLM_SUMMARIZE.value,
    AICapability.LLM_FORMAT_MARKDOWN.value,
    AICapability.LLM_CODEGEN.value,
    AICapability.LLM_VISION.value,
    AICapability.IMAGE_GEN.value,
    AICapability.IMAGE_EDIT.value,
}


def _capability_from_query(raw: str | None) -> AICapability:
    if raw is None or not raw.strip():
        return AICapability.LLM_CHAT
    try:
        capability = AICapability(raw.strip())
    except ValueError as exc:
        raise_invalid(exc)
    if capability.value not in _LLM_CAPABILITY_VALUES:
        raise_invalid(
            ValueError(
                f"capability {capability.value!r} is not supported by registry LLM catalog"
            )
        )
    return capability


def registry_provider_options(
    providers: list[str],
    custom_providers: list[CompanyCustomOpenAICompatibleProvider],
    *,
    llms_display_label: str,
) -> list[str | RegistryProviderOption]:
    options: list[str | RegistryProviderOption] = [
        RegistryProviderOption(value=provider, label=llms_display_label, kind="virtual")
        if provider == LINNEX_LLM_PROVIDER else provider
        for provider in providers
    ]
    options.extend(
        RegistryProviderOption(
            value=f"{CUSTOM_PROVIDER_REF_PREFIX}{provider.id}",
            label=provider.label,
            kind="custom",
            custom_id=provider.id,
        )
        for provider in custom_providers
    )
    return options


async def op_flows_registry_providers_list(
    payload: RegistryProvidersPayload,
    *,
    user: User,
    di: Di,
) -> ListResponse[str | RegistryProviderOption | RegistryProviderGroup]:
    _ = user
    _ = await require_company_member(di)
    capability = _capability_from_query(payload.capability)
    brand = resolve_brand_or_primary(resolve_context_host())
    providers = registry_provider_options(
        di.llm_models_service.get_configured_providers_by_capability(capability),
        di.llm_models_service.get_company_custom_providers_by_capability(capability),
        llms_display_label=brand.llms_display_label,
    )
    items: list[str | RegistryProviderOption | RegistryProviderGroup] = []
    if payload.include_models:
        keys = [p if isinstance(p, str) else p.value for p in providers]
        groups = await di.llm_models_service.company_model_groups(capability, keys)
        items.extend(RegistryProviderGroup(provider=p, models=groups[key]) for p, key in zip(providers, keys, strict=True))
    else:
        items.extend(providers)
    return ListResponse[str | RegistryProviderOption | RegistryProviderGroup](items=items)


async def op_flows_registry_models_list(
    payload: RegistryCatalogPayload,
    *,
    user: User,
    di: Di,
) -> ListResponse[str | JsonObject]:
    _ = user
    _ = await require_company_member(di)
    capability = _capability_from_query(payload.capability)
    try:
        catalog = await di.llm_models_service.get_company_model_ids_by_capability(
            capability,
            payload.provider,
        )
    except ValueError as exc:
        raise_invalid(exc)
    return ListResponse[str | JsonObject](items=catalog)
