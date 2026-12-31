"""Команды AI-провайдеров компании: capability override, custom OpenAI-compatible провайдеры, LLM-контекст.

Хранилище — ``Company.metadata['ai_providers']`` (``core.ai.company_settings.schema``),
секреты шифруются Fernet (``core.ai.company_settings.crypto``). Бренд для подписей каталога
резолвится по `public_host` из payload (REST — Host запроса, WS — `window.location.host`).
"""

from __future__ import annotations

from typing import Literal
from uuid import uuid4

from pydantic import AnyHttpUrl, Field, ValidationError

from apps.frontend.di import Di
from apps.frontend.models import (
    AIProvidersCapabilityUpdate,
    CustomProviderCreate,
    CustomProviderUpdate,
)
from core.ai.company_settings import (
    CUSTOM_PROVIDER_REF_PREFIX,
    PLATFORM_LLM_PROVIDERS,
    CompanyAIProviders,
    CompanyCustomOpenAICompatibleProvider,
    CompanyEmbeddingOverride,
    CompanyLLMOverride,
    CompanyRerankOverride,
    CompanyVoiceOverride,
    encrypt_secret,
    mask_encrypted_secret,
    override_cost_origin,
)
from core.ai.company_settings.platform_defaults import (
    platform_default_model,
    platform_default_provider_for_capability,
)
from core.ai.company_settings.resolver import resolve_llm_fallback_models
from core.ai.company_settings.schema import ProviderConnection
from core.ai.company_settings.speech import speech_models, validate_speech_selection
from core.ai.free_pool import PlatformFreeModelsCache, free_options_for_capability
from core.ai.llm_models_service import selectable_model_ids
from core.ai.model_limits import WINDOW_REQUIRED, custom_model_eligible, deployment_window
from core.ai.models import AIModelRecord
from core.ai.providers import (
    LINNEX_LLM_PROVIDER,
    LLM_CAPABILITIES,
    PROVIDER_INFERENCE,
    VOICE_CAPABILITIES,
    AICapability,
    platform_provider_specs_for_capability,
    provider_display_name,
    validate_platform_provider_for_capability,
)
from core.ai.providers.specs import LLM_PROVIDER_DEFAULT_BASE_URLS
from core.ai.resolver import resolve_ai_model
from core.ai.router_network import has_permitted_proxy, network_policy
from core.config import get_settings
from core.config.models import PlatformBrandConfig
from core.config.router_egress import ProviderEgress
from core.context import require_active_company, reset_context, set_context
from core.errors.boundary import PlatformNotFoundError
from core.llm_context.models import CompanyContextPatch
from core.llm_context.resolver import context_editor_parent, resolve_llm_context_policy
from core.logging import get_logger
from core.models import StrictBaseModel
from core.models.context_models import Context
from core.models.identity_models import SYSTEM_COMPANY_ID, Company, User
from core.platform_brand.resolver import (
    resolve_brand_or_primary,
    resolve_context_host,
)
from core.request_scope import require_company_admin
from core.types import JsonObject, require_json_object
from core.websocket import EmptyPayload, raise_invalid

logger = get_logger(__name__)


class AIProvidersSnapshotPayload(StrictBaseModel):
    public_host: str | None = Field(default=None, description="Host браузера для бренда подписей каталога")


class AIConnectionChange(StrictBaseModel):
    action: Literal["save", "remove"]
    provider: str = Field(min_length=1)
    company_id: str = Field(min_length=1)
    ref: str | None = None
    expected: str | None = None
    label: str | None = Field(default=None, max_length=128)
    api_key: str | None = Field(default=None, repr=False)
    base_url: AnyHttpUrl | None = None


class AIProviderNetworkUpdate(StrictBaseModel):
    provider: str = Field(min_length=1)
    expected: ProviderEgress | None
    mode: ProviderEgress | None


class AIProviderNetwork(StrictBaseModel):
    provider: str
    label: str
    proxy_configured: bool
    inherited: ProviderEgress
    override: ProviderEgress | None
    active: ProviderEgress
    choices: list[ProviderEgress]


class AIProvidersCapabilityPayload(AIProvidersCapabilityUpdate):
    capability: str = Field(min_length=1)


class AIProvidersCapabilityIdPayload(StrictBaseModel):
    capability: str = Field(min_length=1)


class CustomProviderUpdatePayload(CustomProviderUpdate):
    provider_id: str = Field(min_length=1)


class CustomProviderIdPayload(StrictBaseModel):
    provider_id: str = Field(min_length=1)


class AIProvidersMutationResult(StrictBaseModel):
    success: bool = True


class CustomProviderCreated(AIProvidersMutationResult):
    id: str


async def _require_admin_company(di: Di) -> Company:
    _ = await require_company_admin(di.authz_service)
    company = await Company.get(require_active_company().company_id)
    if company is None:
        raise_invalid(ValueError("Unknown company"))
    return company


def _load_aip(company: Company) -> CompanyAIProviders:
    try:
        return CompanyAIProviders.from_metadata(company.metadata)
    except (ValueError, ValidationError) as exc:
        raise RuntimeError(f"company.metadata.ai_providers is corrupt: {exc}") from exc


async def _save_aip(
    company: Company,
    aip: CompanyAIProviders,
) -> None:
    try:
        await company.replace_ai_providers(aip.to_metadata_dict())
    except ValueError as exc:
        raise_invalid(exc)


def _capability_from_payload(capability: str) -> AICapability:
    try:
        return AICapability(capability)
    except ValueError:
        raise_invalid(ValueError(f"unknown capability: {capability!r}"))


def _custom_provider_to_public(p: CompanyCustomOpenAICompatibleProvider) -> JsonObject:
    return {
        "id": p.id,
        "label": p.label,
        "base_url": p.base_url,
        "extra_request_headers": p.extra_request_headers or {},
        "extra_request_body": p.extra_request_body or {},
        "rerank_path": p.rerank_path,
        "capabilities": list(p.capabilities),
        "model_by_capability": dict(p.model_by_capability),
        "key_masked": mask_encrypted_secret(p.api_key_encrypted),
    }


def _llm_override_to_public(
    capability: AICapability, ov: CompanyLLMOverride | None
) -> JsonObject:
    return {
        "capability": capability.value,
        "kind": "llm",
        "configured": ov is not None,
        "connection_ref": ov.connection_ref if ov else None,
        "cost_origin": override_cost_origin(ov) if ov else None,
        "provider": ov.provider if ov else None,
        "model": ov.model if ov else None,
        "base_url": ov.base_url if ov else None,
        "folder_id": ov.folder_id if ov else None,
        "extra_request_headers": (ov.extra_request_headers or {}) if ov else {},
        "fallback_models": (
            [
                require_json_object(
                    fb.model_dump(mode="json", exclude_none=True),
                    "LLM fallback model",
                )
                for fb in (ov.fallback_models or [])
            ]
            if ov
            else []
        ),
        "key_masked": mask_encrypted_secret(ov.api_key_encrypted) if ov and ov.api_key_encrypted else None,
        "platform_default_provider": platform_default_provider_for_capability(capability),
        "platform_default_model": platform_default_model(
            capability,
            ov.provider if (ov and ov.provider in PLATFORM_LLM_PROVIDERS) else None,
        ),
    }


def _embedding_override_to_public(ov: CompanyEmbeddingOverride | None) -> JsonObject:
    return {
        "capability": AICapability.EMBEDDING.value,
        "kind": "embedding",
        "configured": ov is not None,
        "connection_ref": ov.connection_ref if ov else None,
        "cost_origin": override_cost_origin(ov) if ov else None,
        "provider": ov.provider if ov else None,
        "model": ov.model if ov else None,
        "dimension": ov.dimension if ov else None,
        "mrl_output_dimension": ov.mrl_output_dimension if ov else None,
        "base_url": ov.base_url if ov else None,
        "extra_request_headers": (ov.extra_request_headers or {}) if ov else {},
        "key_masked": mask_encrypted_secret(ov.api_key_encrypted) if ov and ov.api_key_encrypted else None,
        "platform_default_provider": platform_default_provider_for_capability(AICapability.EMBEDDING),
        "platform_default_model": get_settings().rag.embedding.api.model,
    }


def _rerank_override_to_public(ov: CompanyRerankOverride | None) -> JsonObject:
    return {
        "capability": AICapability.RERANK.value,
        "kind": "rerank",
        "configured": ov is not None,
        "connection_ref": ov.connection_ref if ov else None,
        "cost_origin": override_cost_origin(ov) if ov else None,
        "enabled": ov.enabled if ov else True,
        "provider": ov.provider if ov else None,
        "model": ov.model if ov else None,
        "base_url": ov.base_url if ov else None,
        "extra_request_headers": (ov.extra_request_headers or {}) if ov else {},
        "key_masked": mask_encrypted_secret(ov.api_key_encrypted) if ov and ov.api_key_encrypted else None,
        "platform_default_provider": platform_default_provider_for_capability(AICapability.RERANK),
    }


def _voice_override_to_public(
    capability: AICapability, ov: CompanyVoiceOverride | None
) -> JsonObject:
    platform_default_provider = platform_default_provider_for_capability(capability)
    if capability == AICapability.VOICE_VAD and platform_default_provider == "mock":
        platform_default_provider = PROVIDER_INFERENCE
    return {
        "capability": capability.value,
        "kind": "voice",
        "response_format": ov.response_format if ov else None,
        "configured": ov is not None,
        "connection_ref": ov.connection_ref if ov else None,
        "cost_origin": override_cost_origin(ov) if ov else None,
        "provider": ov.provider if ov else None,
        "model": ov.model if ov else None,
        "voice": ov.voice if ov else None,
        "language": ov.language if ov else None,
        "sample_rate": ov.sample_rate if ov else None,
        "key_masked": mask_encrypted_secret(ov.api_key_encrypted) if ov and ov.api_key_encrypted else None,
        "platform_default_provider": platform_default_provider,
    }


def _llm_override_for_capability(
    aip: CompanyAIProviders,
    capability: AICapability,
) -> CompanyLLMOverride | None:
    override = aip.get_capability_override(capability)
    if override is None or isinstance(override, CompanyLLMOverride):
        return override
    raise TypeError(f"{capability.value} expects CompanyLLMOverride")


def _voice_override_for_capability(
    aip: CompanyAIProviders,
    capability: AICapability,
) -> CompanyVoiceOverride | None:
    override = aip.get_capability_override(capability)
    if override is None or isinstance(override, CompanyVoiceOverride):
        return override
    raise TypeError(f"{capability.value} expects CompanyVoiceOverride")


def _provider_display_label(
    capability: AICapability,
    provider: str,
    default_label: str,
    brand: PlatformBrandConfig,
) -> str:
    if provider == LINNEX_LLM_PROVIDER:
        return brand.llms_display_label
    if provider == PROVIDER_INFERENCE:
        return brand.voice_product_name if capability in VOICE_CAPABILITIES else brand.models_product_name
    return default_label


def _llms_display_label_for_context() -> str:
    return resolve_brand_or_primary(resolve_context_host()).llms_display_label


def _provider_catalog(
    aip: CompanyAIProviders,
    *,
    brand: PlatformBrandConfig,
    linnex_llms_models: list[JsonObject],
    provider_models: dict[str, dict[str, list[JsonObject]]],
    voice_models: dict[str, dict[str, list[JsonObject]]],
) -> JsonObject:
    """Каталог провайдеров для UI селектора (per capability)."""
    catalog: JsonObject = {}
    models_by_task = {**provider_models, **voice_models}
    for cap in (
        *LLM_CAPABILITIES,
        AICapability.EMBEDDING,
        AICapability.RERANK,
        *VOICE_CAPABILITIES,
    ):
        items: list[JsonObject] = []
        for spec in platform_provider_specs_for_capability(cap):
            p = spec.provider
            models = (
                free_options_for_capability(linnex_llms_models, cap, surface="company")
                if p == LINNEX_LLM_PROVIDER else models_by_task.get(cap.value, {}).get(p)
            )
            if cap == AICapability.EMBEDDING and spec.kind == "platform" and not models:
                continue
            item: JsonObject = {
                "value": p,
                "label": _provider_display_label(cap, p, spec.label, brand),
                "kind": spec.kind,
                "byok_allowed": spec.byok_allowed,
            }
            if models:
                item["models"] = list(models)
            if p == LINNEX_LLM_PROVIDER:
                if not selectable_model_ids(models or []):
                    item["unavailable_reason"] = "no_models"
                item["tooltip_key"] = "settings_page.ai_providers.linnex_llms_provider_tooltip"
            items.append(item)
        for cp in aip.custom_providers:
            if cap.value in cp.capabilities and (
                cap != AICapability.RERANK or cp.rerank_path
            ):
                model_for_capability = cp.model_by_capability.get(cap.value)
                if not custom_model_eligible(get_settings().llm, cap, cp.base_url, model_for_capability):
                    continue
                items.append(
                    {
                        "value": f"custom:{cp.id}",
                        "label": cp.label,
                        "kind": "custom",
                        "custom_id": cp.id,
                        **(
                            {
                                "models": [
                                    {
                                        "value": model_for_capability,
                                        "label": model_for_capability,
                                        "kind": "custom_model",
                                    }
                                ]
                            }
                            if model_for_capability
                            else {}
                        ),
                    }
                )
        catalog[cap.value] = items

    return catalog


async def _provider_model_options() -> dict[str, dict[str, list[JsonObject]]]:
    tasks = (*LLM_CAPABILITIES, AICapability.RERANK, AICapability.EMBEDDING)
    supported = {
        cap: {spec.provider for spec in platform_provider_specs_for_capability(cap) if spec.kind == "platform"}
        for cap in tasks
    }
    storage = get_settings().rag.embedding.api.dimension
    providers = sorted({provider for group in supported.values() for provider in group})
    options: dict[str, dict[str, list[JsonObject]]] = {cap.value: {} for cap in tasks}
    for entry in await AIModelRecord.catalog_entries_asc(providers, dimensions=True):
        for cap in entry.capabilities:
            if cap not in supported or entry.provider not in supported[cap] or not entry.supports(cap):
                continue
            choice = entry.choice()
            if cap == AICapability.EMBEDDING:
                if entry.storage_dimension != storage:
                    continue
                choice.update({
                    "kind": "embedding_model", "native_dimension": entry.native_dimension,
                    "dimension": entry.storage_dimension, "mrl_output_dimension": entry.mrl_output_dimension,
                    "metadata_status": entry.metadata_status, "source": "provider_catalog",
                })
            else:
                choice["kind"] = "provider_model"
            options[cap.value].setdefault(entry.provider, []).append(choice)
    return options


def _model_options(values: list[str], *, kind: str = "provider_model") -> list[JsonObject]:
    return [
        {
            "value": value,
            "label": value,
            "kind": kind,
        }
        for value in values
        if value.strip()
    ]


async def _voice_model_options() -> dict[str, dict[str, list[JsonObject]]]:
    return {
        cap.value: {
            provider: _model_options(models, kind="voice_model") for provider, models in choices.items()
        }
        for cap, choices in (await speech_models()).items()
    }


def _provider_key(
    supplied: str | None, previous: str | None, previous_url: str | None, next_url: str | None,
) -> str | None:
    """A blank field retains the sealed key only for an unchanged provider endpoint."""
    if supplied and supplied.strip():
        return encrypt_secret(supplied.strip())
    if previous and (previous_url or "").strip() != (next_url or "").strip():
        raise ValueError("Changing provider address requires a new API key")
    return previous


def _build_llm_override(
    capability: AICapability, payload: AIProvidersCapabilityUpdate, encrypted: str | None,
) -> CompanyLLMOverride:
    if payload.provider is None:
        raise_invalid(ValueError(f"capability {capability.value}: provider is required"))
    provider = payload.provider.strip()
    if provider != LINNEX_LLM_PROVIDER and not provider.startswith(CUSTOM_PROVIDER_REF_PREFIX):
        if payload.model is None or not payload.model.strip():
            raise_invalid(ValueError((
                    f"capability {capability.value}: model is required for provider={provider!r}; "
                    + f"Free is available only via {_llms_display_label_for_context()}"
                )))
    return CompanyLLMOverride(
        provider=provider,
        api_key_encrypted=encrypted,
        base_url=payload.base_url,
        folder_id=payload.folder_id,
        extra_request_headers=payload.extra_request_headers,
        model=payload.model,
        fallback_models=payload.fallback_models,
    )


async def _build_embedding_override(
    payload: AIProvidersCapabilityUpdate,
    encrypted: str | None,
) -> CompanyEmbeddingOverride:
    if payload.provider is None:
        raise_invalid(ValueError("capability embedding: provider is required"))
    provider = payload.provider.strip()
    if not provider.startswith(CUSTOM_PROVIDER_REF_PREFIX):
        _ = validate_platform_provider_for_capability(provider, AICapability.EMBEDDING)
    model = (payload.model or "").strip()
    if not model:
        raise_invalid(ValueError("capability embedding: model is required"))

    storage_dimension = get_settings().rag.embedding.api.dimension
    if provider.startswith(CUSTOM_PROVIDER_REF_PREFIX):
        if payload.dimension is None:
            raise_invalid(ValueError("capability embedding: dimension is required for custom provider"))
        dimension = payload.dimension
        mrl_output_dimension = payload.mrl_output_dimension
    else:
        catalog_model = await AIModelRecord.by_provider_and_model_id(
            provider,
            model,
        )
        if catalog_model is None or AICapability.EMBEDDING not in catalog_model.capabilities:
            raise_invalid(ValueError(f"capability embedding: model {provider}:{model} is missing from provider model catalog"))
        catalog_storage_dimension = catalog_model.storage_dimension
        if catalog_storage_dimension != storage_dimension:
            raise_invalid(ValueError((
                    f"capability embedding: model {provider}:{model} is not verified "
                    + f"for storage dimension={storage_dimension}"
                )))
        if catalog_storage_dimension is None:
            raise_invalid(ValueError(f"capability embedding: model {provider}:{model} has no verified storage dimension"))
        dimension = catalog_storage_dimension
        mrl_output_dimension = catalog_model.mrl_output_dimension
        if payload.dimension is not None and payload.dimension != dimension:
            raise_invalid(ValueError((
                    f"capability embedding: dimension={payload.dimension} does not match "
                    + f"catalog dimension={dimension} for {provider}:{model}"
                )))
        if (
            payload.mrl_output_dimension is not None
            and payload.mrl_output_dimension != mrl_output_dimension
        ):
            raise_invalid(ValueError((
                    "capability embedding: mrl_output_dimension does not match "
                    + f"catalog value={mrl_output_dimension} for {provider}:{model}"
                )))

    return CompanyEmbeddingOverride(
        provider=provider,
        api_key_encrypted=encrypted,
        base_url=payload.base_url,
        extra_request_headers=payload.extra_request_headers,
        model=model,
        dimension=dimension,
        mrl_output_dimension=mrl_output_dimension,
    )


async def _build_rerank_override(
    payload: AIProvidersCapabilityUpdate,
    encrypted: str | None,
) -> CompanyRerankOverride:
    if payload.enabled is False:
        return CompanyRerankOverride(enabled=False)
    if payload.provider is None:
        raise_invalid(ValueError("capability rerank: provider is required"))
    provider = payload.provider.strip()
    model = (payload.model or "").strip()
    if not provider.startswith(CUSTOM_PROVIDER_REF_PREFIX):
        _ = validate_platform_provider_for_capability(provider, AICapability.RERANK)
        if not model:
            raise_invalid(ValueError("capability rerank: model is required"))
        catalog_model = await AIModelRecord.by_provider_and_model_id(
            provider,
            model,
        )
        if catalog_model is None or AICapability.RERANK not in catalog_model.capabilities:
            raise_invalid(ValueError(f"capability rerank: model {provider}:{model} is missing from provider model catalog"))
    elif not model:
        raise_invalid(ValueError("capability rerank: model is required for custom provider"))

    return CompanyRerankOverride(
        enabled=True,
        provider=provider,
        model=model,
        api_key_encrypted=encrypted,
        base_url=payload.base_url,
        extra_request_headers=payload.extra_request_headers,
    )


async def _build_voice_override(
    capability: AICapability,
    payload: AIProvidersCapabilityUpdate,
    encrypted: str | None,
) -> CompanyVoiceOverride:
    if payload.folder_id is not None or payload.base_url or payload.extra_request_headers:
        raise ValueError("Configure speech transport on the connection")
    if payload.provider is None:
        raise_invalid(ValueError("capability voice: provider is required"))
    provider = payload.provider.strip()
    await validate_speech_selection(
        capability, provider, payload.model,
        voice_label=resolve_brand_or_primary(resolve_context_host()).voice_product_name,
    )
    return CompanyVoiceOverride(
        provider=provider,
        api_key_encrypted=encrypted,
        model=payload.model,
        voice=payload.voice,
        response_format=payload.response_format,
        language=payload.language,
        sample_rate=payload.sample_rate,
    )


def _public_capabilities(aip: CompanyAIProviders) -> list[JsonObject]:
    items: list[JsonObject] = []
    for cap in LLM_CAPABILITIES:
        items.append(_llm_override_to_public(cap, _llm_override_for_capability(aip, cap)))
    items.append(_embedding_override_to_public(aip.embedding))
    items.append(_rerank_override_to_public(aip.rerank))
    for cap in VOICE_CAPABILITIES:
        items.append(_voice_override_to_public(cap, _voice_override_for_capability(aip, cap)))
    return items


def _public_llm_context(aip: CompanyAIProviders) -> JsonObject:
    settings = get_settings().llm_context
    return {
        "inherited": context_editor_parent(settings),
        "configured": aip.llm_context is not None,
        "config": (
            require_json_object(
                aip.llm_context.model_dump(mode="json", exclude_none=True),
                "company LLM context",
            )
            if aip.llm_context is not None
            else {}
        ),
        "resolved": context_editor_parent(settings, company=aip.llm_context),
        "default_profile": settings.default_profile,
        "profiles": list(settings.profiles.keys()),
        "budgets": list(settings.budgets.keys()),
    }


def _validated_ai_providers(aip: CompanyAIProviders) -> CompanyAIProviders:
    return CompanyAIProviders.model_validate(
        require_json_object(aip.model_dump(mode="json"), "CompanyAIProviders")
    )


async def _network_rows(di: Di, company: Company, aip: CompanyAIProviders) -> list[AIProviderNetwork]:
    access = di.router_http.access
    base = access.control.egress.policy if access else get_settings().proxy.router
    inherited = await network_policy(base, company.company_id, inherited=True)
    configured = aip.egress or {}
    effective = inherited.scoped(configured)
    names = {key: provider_display_name(key) for key in LLM_PROVIDER_DEFAULT_BASE_URLS}
    names.update({f"{CUSTOM_PROVIDER_REF_PREFIX}{p.id}": p.label for p in aip.custom_providers})
    endpoints = dict(LLM_PROVIDER_DEFAULT_BASE_URLS)
    endpoints.update({f"{CUSTOM_PROVIDER_REF_PREFIX}{p.id}": str(p.base_url) for p in aip.custom_providers})
    return [
        AIProviderNetwork(
            provider=key, label=names[key], inherited=inherited.mode_for(key), override=configured.get(key),
            active=effective.mode_for(key), choices=list(inherited.choices(key)),
            proxy_configured=bool(access and has_permitted_proxy(access.proxy, inherited, endpoints[key])),
        )
        for key in sorted(names, key=lambda item: names[item].casefold())
    ]


async def op_ai_providers_connection_change(
    payload: AIConnectionChange, *, user: User, di: Di,
) -> AIProvidersMutationResult:
    company = await _require_admin_company(di)
    profile = _load_aip(company)
    ref = payload.ref if payload.ref is not None else uuid4().hex
    connections = profile.connections.copy()
    previous = connections.get(ref)
    if (company.company_id != payload.company_id or (payload.ref is not None and not previous)
            or (previous and previous.provider != payload.provider)
            or payload.expected != (previous.version if previous else None)):
        raise_invalid(ValueError("Connection changed. Reload before saving."))
    if payload.action == "remove":
        if not previous or profile.connection_tasks(ref):
            raise_invalid(ValueError("Unassign the connection from all tasks before removing it."))
        del connections[ref]
    else:
        label = (payload.label or "").strip()
        if not label or any(
            key != ref and row.provider == payload.provider and row.label.casefold() == label.casefold()
            for key, row in connections.items()
        ):
            raise_invalid(ValueError("A unique connection name is required."))
        target = previous.base_url if previous else None
        if payload.base_url is not None:
            url = payload.base_url
            if previous or url.username or url.password or url.query or url.fragment:
                raise_invalid(ValueError("Only a new connection can set a provider address without credentials or query."))
            target = str(url).rstrip("/")
        encrypted = _provider_key(payload.api_key, previous.api_key_encrypted if previous else None, target, target)
        if not encrypted:
            raise_invalid(ValueError("Provider key is required"))
        try:
            connections[ref] = ProviderConnection(
                provider=payload.provider, label=label, api_key_encrypted=encrypted, base_url=target,
            )
        except ValidationError:
            raise_invalid(ValueError("This provider does not accept a company key"))
    await _save_aip(company, _validated_ai_providers(profile.model_copy(update={"connections": connections})))
    logger.info("ai_providers.connection_changed", company_id=company.company_id, user_id=user.user_id,
                provider=payload.provider, action=payload.action)
    return AIProvidersMutationResult()


async def op_ai_providers_network_update(
    payload: AIProviderNetworkUpdate, *, user: User, di: Di,
) -> AIProviderNetwork:
    company = await _require_admin_company(di)
    aip = _load_aip(company)
    entries = await _network_rows(di, company, aip)
    current = next((entry for entry in entries if entry.provider == payload.provider), None)
    if current is None or (payload.mode is not None and payload.mode not in current.choices):
        raise_invalid(ValueError("Network route is not permitted for this provider"))
    if current.override != payload.expected:
        raise_invalid(ValueError("Provider network policy changed. Reload before saving."))
    routes = dict(aip.egress or {})
    if payload.mode is None:
        _ = routes.pop(payload.provider, None)
    else:
        routes[payload.provider] = payload.mode
    updated = _validated_ai_providers(aip.model_copy(update={"egress": routes or None}))
    await _save_aip(company, updated)
    logger.info("ai_providers.network_updated", company_id=company.company_id, user_id=user.user_id,
                provider=payload.provider, previous=payload.expected, mode=payload.mode)
    return next(row for row in await _network_rows(di, company, updated) if row.provider == payload.provider)


async def op_ai_providers_snapshot(
    payload: AIProvidersSnapshotPayload, *, user: User, di: Di
) -> JsonObject:
    """Снимок: capabilities + custom-провайдеры + каталог селектора + LLM-контекст."""
    _ = user
    company = await _require_admin_company(di)
    aip = _load_aip(company)
    brand = resolve_brand_or_primary(payload.public_host)
    linnex_llms_models = await di.platform_free_models_cache.read_linnex_llms_model_options()
    return {
        "network": {
            "system": company.company_id == SYSTEM_COMPANY_ID,
            "providers": [require_json_object(row.model_dump(mode="json")) for row in await _network_rows(di, company, aip)],
        },
        "connections": [
            {"ref": ref, "provider": entry.provider, "label": entry.label, "version": entry.version,
             "key_masked": mask_encrypted_secret(entry.api_key_encrypted), "base_url": entry.base_url}
            for ref, entry in aip.connections.items()
        ],
        "capabilities": _public_capabilities(aip),
        "custom_capabilities": list(CompanyCustomOpenAICompatibleProvider.supported_capabilities),
        "custom_providers": [_custom_provider_to_public(p) for p in aip.custom_providers],
        "catalog": _provider_catalog(
            aip,
            brand=brand,
            linnex_llms_models=linnex_llms_models,
            provider_models=await _provider_model_options(),
            voice_models=await _voice_model_options(),
        ),
        "llm_context": _public_llm_context(aip),
    }


async def op_ai_providers_llm_context_update(
    payload: CompanyContextPatch, *, user: User, di: Di
) -> AIProvidersMutationResult:
    _ = user
    company = await _require_admin_company(di)
    aip = _load_aip(company)
    try:
        patch = CompanyContextPatch.model_validate(
            require_json_object(payload.model_dump(mode="json", exclude_none=True), "CompanyContextPatch")
        )
        _ = resolve_llm_context_policy(config=get_settings().llm_context, company=patch)
        for flow_id in patch.flow_overrides or {}:
            _ = resolve_llm_context_policy(company=patch, flow_id=flow_id)
        updated_aip = _validated_ai_providers(aip.model_copy(update={"llm_context": patch}))
    except (ValueError, ValidationError) as exc:
        raise_invalid(exc)
    await _save_aip(company, updated_aip)
    logger.info("ai_providers.llm_context_updated", company_id=company.company_id)
    return AIProvidersMutationResult()


async def op_ai_providers_llm_context_remove(
    payload: EmptyPayload, *, user: User, di: Di
) -> AIProvidersMutationResult:
    _ = payload, user
    company = await _require_admin_company(di)
    aip = _load_aip(company)
    updated_aip = _validated_ai_providers(aip.model_copy(update={"llm_context": None}))
    await _save_aip(company, updated_aip)
    logger.info("ai_providers.llm_context_removed", company_id=company.company_id)
    return AIProvidersMutationResult()


async def _check_model_choices(
    payload: AIProvidersCapabilityUpdate, capability: AICapability, free_models: PlatformFreeModelsCache,
    aip: CompanyAIProviders,
) -> None:
    """Validate the primary and ordered fallbacks against the same catalogs as the editor."""
    choices = [(payload.provider, payload.model)]
    choices.extend((item.provider, item.model) for item in payload.fallback_models or [])
    candidates: set[str] = set()
    free_choices: set[str] = set()
    for raw_provider, raw_model in choices:
        provider = (raw_provider or "").strip()
        model = (raw_model or "").strip()
        if provider == LINNEX_LLM_PROVIDER:
            if not model:
                raise ValueError("Select Free or a specific model from the free pool.")
            free_choices.add(model)
        elif provider.startswith(CUSTOM_PROVIDER_REF_PREFIX):
            if capability in WINDOW_REQUIRED:
                try:
                    custom = aip.find_custom(provider.removeprefix(CUSTOM_PROVIDER_REF_PREFIX))
                except KeyError as exc:
                    raise ValueError(f"Unknown custom provider {provider}") from exc
                selected = model or custom.model_by_capability.get(capability.value)
                if not custom_model_eligible(get_settings().llm, capability, custom.base_url, selected):
                    raise ValueError(f"Unknown context window for {provider}. Choose another model.")
        elif provider and model:
            candidates.add(f"{provider}:{model}")
    blocked: set[str] = set()
    if free_choices:
        pins = await free_models.read_linnex_llms_model_options()
        options = free_options_for_capability(pins, capability, surface="company")
        blocked = free_choices.difference(selectable_model_ids(options))
    if candidates:
        catalog = await AIModelRecord.catalog_entries_by_id_unordered(candidates)
        blocked.update(key for key, entry in catalog.items() if not entry.usable_for(capability))
        if capability in WINDOW_REQUIRED:
            for key in candidates.difference(catalog):
                provider, _, model = key.partition(":")
                if not deployment_window(get_settings().llm, provider, model):
                    blocked.add(key)
    if blocked:
        raise ValueError(f"Model {min(blocked)} is unavailable. Choose another model.")


async def op_ai_providers_capability_update(
    payload: AIProvidersCapabilityPayload, *, user: User, di: Di
) -> AIProvidersMutationResult:
    _ = user
    company = await _require_admin_company(di)
    cap = _capability_from_payload(payload.capability)
    aip = _load_aip(company)
    try:
        if cap not in VOICE_CAPABILITIES and not (cap == AICapability.RERANK and payload.enabled is False):
            await _check_model_choices(payload, cap, di.platform_free_models_cache, aip)
        previous = aip.get_capability_override(cap)
        if previous and previous.provider != (payload.provider or "").strip():
            previous = None
        ref = payload.connection_ref
        if ref is None and previous and not (payload.api_key or "").strip():
            ref = previous.connection_ref
        if ref:
            connection = aip.connections.get(ref)
            if (not connection or connection.provider != payload.provider or (payload.api_key or "").strip()
                    or (payload.base_url and payload.base_url != connection.base_url)
                    or (cap in VOICE_CAPABILITIES and connection.base_url)):
                raise ValueError("Invalid provider connection or address")
            payload = payload.model_copy(update={"base_url": connection.base_url})
            encrypted = connection.api_key_encrypted
        else:
            encrypted = _provider_key(payload.api_key, None, None, payload.base_url)
        if cap in LLM_CAPABILITIES:
            updated_override: (
                CompanyLLMOverride | CompanyEmbeddingOverride | CompanyRerankOverride | CompanyVoiceOverride
            ) = _build_llm_override(cap, payload, encrypted)
            _ = resolve_llm_fallback_models(
                aip, cap, primary_origin=override_cost_origin(updated_override),
                fallback_models=updated_override.fallback_models,
            )
        elif cap == AICapability.EMBEDDING:
            updated_override = await _build_embedding_override(payload, encrypted)
        elif cap == AICapability.RERANK:
            updated_override = await _build_rerank_override(payload, encrypted)
        elif cap in VOICE_CAPABILITIES:
            updated_override = await _build_voice_override(cap, payload, encrypted)
            if (isinstance(previous, CompanyVoiceOverride) and cap == AICapability.VOICE_TTS
                    and "response_format" not in payload.model_fields_set):
                updated_override.response_format = previous.response_format
        else:
            raise_invalid(ValueError(f"capability {payload.capability} is not supported"))
        updated_override.connection_ref = ref or None
        updated_aip = _validated_ai_providers(aip.model_copy(update={cap.value: updated_override}))
    except (ValueError, ValidationError) as exc:
        raise_invalid(exc)
    await _save_aip(company, updated_aip)
    logger.info(
        "ai_providers.capability_updated",
        capability=payload.capability,
        company_id=company.company_id,
        provider=payload.provider,
    )
    return AIProvidersMutationResult()


async def op_ai_providers_capability_remove(
    payload: AIProvidersCapabilityIdPayload, *, user: User, di: Di
) -> AIProvidersMutationResult:
    _ = user
    company = await _require_admin_company(di)
    cap = _capability_from_payload(payload.capability)
    aip = _load_aip(company)
    updated_aip = _validated_ai_providers(aip.model_copy(update={cap.value: None}))
    await _save_aip(company, updated_aip)
    logger.info("ai_providers.capability_removed", capability=payload.capability, company_id=company.company_id)
    return AIProvidersMutationResult()


async def op_ai_providers_custom_create(
    payload: CustomProviderCreate, *, user: User, di: Di
) -> CustomProviderCreated:
    _ = user
    company = await _require_admin_company(di)
    aip = _load_aip(company)
    if any(p.id == payload.id for p in aip.custom_providers):
        raise_invalid(ValueError(f"custom provider {payload.id!r} already exists"))
    try:
        if not payload.api_key.strip():
            raise ValueError("Provider key is required")
        built_provider = CompanyCustomOpenAICompatibleProvider(
            id=payload.id,
            label=payload.label,
            base_url=payload.base_url,
            api_key_encrypted=encrypt_secret(payload.api_key.strip()),
            extra_request_headers=payload.extra_request_headers,
            extra_request_body=payload.extra_request_body,
            rerank_path=payload.rerank_path,
            capabilities=payload.capabilities,
            model_by_capability=payload.model_by_capability,
        )
        built_provider.validate_connection()
        updated_aip = _validated_ai_providers(
            aip.model_copy(update={"custom_providers": [*aip.custom_providers, built_provider]})
        )
    except (ValueError, ValidationError) as exc:
        raise_invalid(exc)
    await _save_aip(company, updated_aip)
    return CustomProviderCreated(id=built_provider.id)


async def op_ai_providers_custom_update(
    payload: CustomProviderUpdatePayload, *, user: User, di: Di
) -> AIProvidersMutationResult:
    _ = user
    company = await _require_admin_company(di)
    aip = _load_aip(company)
    try:
        existing = aip.find_custom(payload.provider_id)
    except KeyError as exc:
        raise PlatformNotFoundError(f"custom provider {payload.provider_id!r} not found", error_code='not_found') from exc
    try:
        base_url = payload.base_url if payload.base_url is not None else existing.base_url
        api_key_encrypted = _provider_key(payload.api_key, existing.api_key_encrypted, existing.base_url, base_url)
        if not api_key_encrypted:
            raise ValueError("Provider API key is required")
        built_provider = CompanyCustomOpenAICompatibleProvider(
            id=existing.id,
            label=payload.label if payload.label is not None else existing.label,
            base_url=base_url,
            api_key_encrypted=api_key_encrypted,
            extra_request_headers=(
                payload.extra_request_headers
                if payload.extra_request_headers is not None
                else existing.extra_request_headers
            ),
            extra_request_body=(
                payload.extra_request_body if payload.extra_request_body is not None else existing.extra_request_body
            ),
            rerank_path=payload.rerank_path if payload.rerank_path is not None else existing.rerank_path,
            capabilities=payload.capabilities if payload.capabilities is not None else existing.capabilities,
            model_by_capability=(
                payload.model_by_capability
                if payload.model_by_capability is not None
                else existing.model_by_capability
            ),
        )
        built_provider.validate_connection()
        updated_providers = [built_provider if p.id == payload.provider_id else p for p in aip.custom_providers]
        updated_aip = _validated_ai_providers(aip.model_copy(update={"custom_providers": updated_providers}))
    except (ValueError, ValidationError) as exc:
        raise_invalid(exc)
    await _save_aip(company, updated_aip)
    return AIProvidersMutationResult()


async def op_ai_providers_custom_remove(
    payload: CustomProviderIdPayload, *, user: User, di: Di
) -> AIProvidersMutationResult:
    _ = user
    company = await _require_admin_company(di)
    aip = _load_aip(company)
    if not any(p.id == payload.provider_id for p in aip.custom_providers):
        raise PlatformNotFoundError(f"custom provider {payload.provider_id!r} not found", error_code='not_found')
    ref = f"{CUSTOM_PROVIDER_REF_PREFIX}{payload.provider_id}"
    used_in: list[str] = []
    for cap in LLM_CAPABILITIES:
        ov = _llm_override_for_capability(aip, cap)
        if ov and (ov.provider == ref or any(item.provider == ref for item in ov.fallback_models or ())):
            used_in.append(cap.value)
    if aip.embedding is not None and aip.embedding.provider == ref:
        used_in.append(AICapability.EMBEDDING.value)
    if aip.rerank is not None and aip.rerank.provider == ref:
        used_in.append(AICapability.RERANK.value)
    for cap in (AICapability.VOICE_STT, AICapability.VOICE_TTS):
        ov = aip.get_capability_override(cap)
        if isinstance(ov, CompanyVoiceOverride) and ov.provider == ref:
            used_in.append(cap.value)
    if used_in:
        raise_invalid(
            ValueError(
                "custom_provider_in_use: remove capability overrides before deleting the custom provider: "
                + ", ".join(used_in)
            )
        )
    updated_providers = [p for p in aip.custom_providers if p.id != payload.provider_id]
    routes = {key: mode for key, mode in (aip.egress or {}).items() if key != ref}
    updated_aip = _validated_ai_providers(aip.model_copy(update={"custom_providers": updated_providers, "egress": routes or None}))
    await _save_aip(company, updated_aip)
    return AIProvidersMutationResult()


async def op_ai_providers_resolved(
    payload: EmptyPayload, *, user: User, di: Di
) -> JsonObject:
    """Диагностика: что резолвится для текущей компании по всем capabilities."""
    _ = payload
    company = await _require_admin_company(di)
    context_token = set_context(Context(user=user, active_company=company, channel="settings_resolved"))
    try:
        items: list[JsonObject] = []
        aip = _load_aip(company)
        for cap in LLM_CAPABILITIES:
            override = _llm_override_for_capability(aip, cap)
            resolved_llm = resolve_ai_model(cap, include_platform_default=True)
            if resolved_llm is None:
                items.append(
                    {"capability": cap.value, "resolved": False, "reason": "platform_default_not_configured"}
                )
                continue
            items.append(
                {
                    "capability": cap.value,
                    "resolved": True,
                    "provider": resolved_llm.provider,
                    "model": resolved_llm.model,
                    "base_url": resolved_llm.base_url,
                    "cost_origin": resolved_llm.cost_origin,
                    "custom_provider_id": resolved_llm.metadata.get("custom_provider_id"),
                    "fallback_models": [
                        {"provider": item.provider, "model": item.model}
                        for item in (override.fallback_models or ())
                    ] if override else [],
                }
            )
        resolved_embedding = resolve_ai_model(AICapability.EMBEDDING, include_platform_default=True)
        items.append(
            {
                "capability": AICapability.EMBEDDING.value,
                "resolved": resolved_embedding is not None,
                "provider": resolved_embedding.provider if resolved_embedding else None,
                "model": resolved_embedding.model if resolved_embedding else None,
                "dimension": resolved_embedding.dimension if resolved_embedding else None,
                "mrl_output_dimension": resolved_embedding.mrl_output_dimension if resolved_embedding else None,
                "base_url": resolved_embedding.base_url if resolved_embedding else None,
                "cost_origin": resolved_embedding.cost_origin if resolved_embedding else "platform",
                "custom_provider_id": (
                    resolved_embedding.metadata.get("custom_provider_id") if resolved_embedding else None
                ),
            }
        )
        resolved_rerank = resolve_ai_model(AICapability.RERANK, include_platform_default=False)
        items.append(
            {
                "capability": AICapability.RERANK.value,
                "resolved": resolved_rerank is not None,
                "enabled": resolved_rerank.metadata.get("enabled") if resolved_rerank else None,
                "provider": resolved_rerank.provider if resolved_rerank else None,
                "model": resolved_rerank.model if resolved_rerank else None,
                "url": resolved_rerank.endpoint_url if resolved_rerank else None,
                "cost_origin": resolved_rerank.cost_origin if resolved_rerank else "platform",
                "custom_provider_id": resolved_rerank.metadata.get("custom_provider_id") if resolved_rerank else None,
            }
        )
        for cap in VOICE_CAPABILITIES:
            resolved_voice = resolve_ai_model(cap, include_platform_default=False)
            items.append(
                {
                    "capability": cap.value,
                    "resolved": resolved_voice is not None,
                    "provider": resolved_voice.provider if resolved_voice else None,
                    "model": resolved_voice.model if resolved_voice else None,
                    "cost_origin": resolved_voice.cost_origin if resolved_voice else "platform",
                    "custom_provider_id": resolved_voice.metadata.get("custom_provider_id") if resolved_voice else None,
                }
            )
        return {"items": items}
    finally:
        reset_context(context_token)
