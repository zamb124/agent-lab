"""Canonical company-aware AI capability resolver."""

from __future__ import annotations

from core.ai.company_settings.resolver import (
    COST_ORIGIN_COMPANY,
    COST_ORIGIN_PLATFORM,
    CompanyResolvedEmbedding,
    CompanyResolvedLLM,
    CompanyResolvedRerank,
    CompanyResolvedVoice,
    CostOrigin,
    resolve_company_custom_llm_provider_ref,
    resolve_company_embedding,
    resolve_company_llm,
    resolve_company_rerank,
    resolve_company_voice,
)
from core.ai.company_settings.schema import (
    CUSTOM_PROVIDER_REF_PREFIX,
    CompanyAIProviders,
)
from core.ai.models import AICostOrigin, ResolvedAIModel
from core.ai.platform_config import require_ai_platform
from core.ai.providers import (
    LINNEX_LLM_PROVIDER,
    LLM_CAPABILITIES,
    AICapability,
)
from core.ai.requirements import AIRequestRequirements, AISelection


def _cost_origin(value: CostOrigin) -> AICostOrigin:
    if value == COST_ORIGIN_COMPANY:
        return "company"
    return "platform"


def _from_resolved_llm(capability: AICapability, resolved: CompanyResolvedLLM) -> ResolvedAIModel:
    return ResolvedAIModel(
        capability=capability,
        provider=resolved.provider,
        model=resolved.model,
        base_url=resolved.base_url,
        folder_id=resolved.folder_id,
        headers=dict(resolved.extra_request_headers or {}),
        body=dict(resolved.extra_request_body or {}),
        cost_origin=_cost_origin(resolved.cost_origin),
        connection_id=resolved.connection_id,
        fallback_models=resolved.fallback_models or (),
        metadata={"custom_provider_id": resolved.custom_provider_id},
    )


def _from_resolved_embedding(resolved: CompanyResolvedEmbedding) -> ResolvedAIModel:
    return ResolvedAIModel(
        capability=AICapability.EMBEDDING,
        provider=resolved.provider,
        model=resolved.model,
        base_url=resolved.base_url,
        api_key=resolved.api_key,
        headers=dict(resolved.extra_request_headers or {}),
        dimension=resolved.dimension,
        mrl_output_dimension=resolved.mrl_output_dimension,
        cost_origin=_cost_origin(resolved.cost_origin),
        metadata={"custom_provider_id": resolved.custom_provider_id},
    )


def _from_resolved_rerank(resolved: CompanyResolvedRerank) -> ResolvedAIModel:
    return ResolvedAIModel(
        capability=AICapability.RERANK,
        provider=resolved.provider,
        model=resolved.model,
        endpoint_url=resolved.url,
        api_key=resolved.api_key,
        headers=dict(resolved.extra_request_headers or {}),
        cost_origin=_cost_origin(resolved.cost_origin),
        metadata={
            "enabled": resolved.enabled,
            "custom_provider_id": resolved.custom_provider_id,
        },
    )


def _from_resolved_voice(capability: AICapability, resolved: CompanyResolvedVoice) -> ResolvedAIModel:
    return ResolvedAIModel(
        capability=capability,
        provider=resolved.provider,
        model=resolved.model,
        base_url=resolved.base_url,
        api_key=resolved.api_key,
        headers=dict(resolved.extra_request_headers or {}),
        cost_origin=_cost_origin(resolved.cost_origin),
        metadata={
            "voice": resolved.voice,
            "language": resolved.language,
            "sample_rate": resolved.sample_rate,
            "custom_provider_id": resolved.custom_provider_id,
        },
    )


def _resolve_platform_embedding_default() -> CompanyResolvedEmbedding:
    embedding = require_ai_platform().rag.embedding
    return CompanyResolvedEmbedding(
        provider=embedding.provider,
        model=embedding.api.model,
        base_url="",
        cost_origin=COST_ORIGIN_PLATFORM,
        dimension=embedding.api.dimension,
        mrl_output_dimension=embedding.api.mrl_output_dimension,
    )


def _resolve_platform_rerank_default() -> CompanyResolvedRerank:
    rr = require_ai_platform().rag.reranker
    model = rr.api.model if rr.api is not None else None
    return CompanyResolvedRerank(
        enabled=rr.enabled,
        provider=rr.provider if rr.enabled else None,
        model=model if rr.enabled else None,
        url=rr.base_url if rr.enabled else None,
        api_key=None,
        extra_request_headers=None,
        cost_origin=COST_ORIGIN_PLATFORM,
        custom_provider_id=None,
    )


def _validate_resolved_requirements(
    resolved: ResolvedAIModel,
    requirements: AIRequestRequirements,
) -> None:
    if resolved.capability == AICapability.EMBEDDING and requirements.embedding_dimension is not None:
        if resolved.dimension != requirements.embedding_dimension:
            raise ValueError(
                "embedding dimension mismatch: "
                + f"required={requirements.embedding_dimension}, resolved={resolved.dimension}, "
                + f"provider={resolved.provider!r}, model={resolved.model!r}"
            )
    if requirements.free_only and resolved.provider != LINNEX_LLM_PROVIDER and (
        resolved.model_record is None or resolved.model_record.is_free is not True
    ):
        raise ValueError(
            f"capability {resolved.capability.value}: resolved model "
            + f"{resolved.provider}:{resolved.model} is not free"
        )
    if requirements.structured_output and resolved.model_record is not None and not resolved.model_record.supports_json_schema:
        raise ValueError(
            f"capability {resolved.capability.value}: resolved model "
            + f"{resolved.provider}:{resolved.model} does not support structured output"
        )


def _resolve_explicit_llm_selection(
    capability: AICapability,
    selection: AISelection,
    providers: CompanyAIProviders | None,
) -> ResolvedAIModel:
    if selection.provider.startswith(CUSTOM_PROVIDER_REF_PREFIX):
        return _from_resolved_llm(
            capability,
            resolve_company_custom_llm_provider_ref(
                selection.provider,
                capability=capability,
                model=selection.model,
                providers=providers,
            ),
        )
    return ResolvedAIModel(
        capability=capability,
        provider=selection.provider,
        model=selection.model,
        cost_origin="platform",
    )


def resolve_ai_model(
    capability: AICapability,
    requirements: AIRequestRequirements | None = None,
    selection: AISelection | None = None,
    *,
    include_platform_default: bool = True,
    include_company_fallbacks: bool = True,
    providers: CompanyAIProviders | None = None,
) -> ResolvedAIModel | None:
    """Resolve any AI capability into the single runtime model contract."""
    req = requirements or AIRequestRequirements()
    if capability in LLM_CAPABILITIES:
        if selection is not None:
            explicit = _resolve_explicit_llm_selection(capability, selection, providers)
            _validate_resolved_requirements(explicit, req)
            return explicit
        resolved_llm = resolve_company_llm(
            capability,
            include_company_fallbacks=include_company_fallbacks,
            providers=providers,
            include_platform_default=include_platform_default,
        )
        if resolved_llm is None:
            return None
        resolved_ai = _from_resolved_llm(capability, resolved_llm)
        _validate_resolved_requirements(resolved_ai, req)
        return resolved_ai

    if capability == AICapability.EMBEDDING:
        resolved_embedding = resolve_company_embedding(providers)
        if resolved_embedding is None and include_platform_default:
            resolved_embedding = _resolve_platform_embedding_default()
        if resolved_embedding is None:
            return None
        resolved_ai = _from_resolved_embedding(resolved_embedding)
        _validate_resolved_requirements(resolved_ai, req)
        return resolved_ai

    if capability == AICapability.RERANK:
        resolved_rerank = resolve_company_rerank(providers)
        if resolved_rerank is None and include_platform_default:
            resolved_rerank = _resolve_platform_rerank_default()
        if resolved_rerank is None:
            return None
        resolved_ai = _from_resolved_rerank(resolved_rerank)
        _validate_resolved_requirements(resolved_ai, req)
        return resolved_ai

    resolved_voice = resolve_company_voice(capability, providers)
    if resolved_voice is None:
        return None
    resolved_ai = _from_resolved_voice(capability, resolved_voice)
    _validate_resolved_requirements(resolved_ai, req)
    return resolved_ai


__all__ = [
    "COST_ORIGIN_COMPANY",
    "COST_ORIGIN_PLATFORM",
    "AICapability",
    "CostOrigin",
    "ResolvedAIModel",
    "resolve_ai_model",
]
