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
from core.ai.llm_models_service import selectable_model_ids
from core.ai.providers import (
    LINNEX_LLM_PROVIDER,
    LLM_CAPABILITY_VALUES,
    AICapability,
    platform_provider_specs_for_capability,
    provider_display_name,
)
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


def _capability_from_query(raw: str | None) -> AICapability:
    if raw is None or not raw.strip():
        return AICapability.LLM_CHAT
    try:
        capability = AICapability(raw.strip())
    except ValueError as exc:
        raise_invalid(exc)
    if capability.value not in LLM_CAPABILITY_VALUES:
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
) -> list[RegistryProviderOption]:
    options: list[RegistryProviderOption] = [
        RegistryProviderOption(value=provider, label=llms_display_label, kind="virtual")
        if provider == LINNEX_LLM_PROVIDER
        else RegistryProviderOption(value=provider, label=provider_display_name(provider), kind="platform")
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
) -> ListResponse[RegistryProviderOption | RegistryProviderGroup]:
    _ = user
    _ = await require_company_member(di)
    capability = _capability_from_query(payload.capability)
    brand = resolve_brand_or_primary(resolve_context_host())
    providers = registry_provider_options(
        di.llm_models_service.get_configured_providers_by_capability(capability),
        di.llm_models_service.get_company_custom_providers_by_capability(capability),
        llms_display_label=brand.llms_display_label,
    )
    keys = [p.value for p in providers]
    groups = await di.llm_models_service.company_model_groups(capability, keys)
    # Public adapter names only. Never enumerate another company's connections or
    # return a stale platform catalog for an unconfigured provider.
    for spec in platform_provider_specs_for_capability(capability):
        if spec.kind == "platform" and spec.provider not in groups:
            providers.append(RegistryProviderOption(
                value=spec.provider, label=spec.label, kind="platform", unavailable_reason="not_connected",
            ))
            groups[spec.provider] = []
    items: list[RegistryProviderOption | RegistryProviderGroup] = []
    for option in providers:
        models = groups[option.value]
        if not option.unavailable_reason and not selectable_model_ids(models):
            option.unavailable_reason = "unavailable" if models else "no_models"
        items.append(RegistryProviderGroup(provider=option, models=models) if payload.include_models else option)
    return ListResponse[RegistryProviderOption | RegistryProviderGroup](items=items)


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
