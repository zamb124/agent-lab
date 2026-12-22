"""
Итоговый ``base_url`` эмбеддингов для PgVectorProvider /
``core.ai.embedding_client.AIEmbeddingClient`` из Pydantic-конфига.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from core.ai.models.contracts import AICostOrigin
from core.ai.providers import (
    PROVIDER_LITSERVE,
    AICapability,
    validate_platform_provider_for_capability,
)
from core.config.llm_openai_compat import resolve_provider_openai_v1_base_url
from core.config.openai_v1_base_url import normalize_openai_v1_base_url

if TYPE_CHECKING:
    from core.config.models import EmbeddingConfig, LLMConfig


@dataclass(frozen=True)
class RagEmbeddingRuntime:
    """Поля из ``rag.embedding`` + вычисленный корень OpenAI-совместимого API (``…/v1``)."""

    cost_origin: AICostOrigin
    provider: str
    model: str
    dimension: int
    base_url: str
    mrl_output_dimension: int | None = None
    extra_request_headers: dict[str, str] | None = None
    query_instruction: str | None = None


def default_embedding_base_url(provider: str, llm: "LLMConfig", litserve_v1_base_url: str) -> str:
    """Только адрес выбранного провайдера. Для custom явный адрес обязателен."""
    slug = validate_platform_provider_for_capability(provider, AICapability.EMBEDDING)
    if slug == PROVIDER_LITSERVE:
        return litserve_v1_base_url
    return resolve_provider_openai_v1_base_url(llm, slug)


def resolve_rag_embedding_runtime(
    embedding: "EmbeddingConfig",
    llm: "LLMConfig",
    litserve_v1_base_url: str,
) -> RagEmbeddingRuntime:
    """
    ``embedding.api`` + источник ``base_url``:

    - OpenAI-compatible provider: ``api.base_url`` или корень из соответствующего ``llm.<provider>``.
    - ``provider_litserve``: ``api.base_url`` при непустом значении, иначе
      ``litserve_v1_base_url`` — канонический ``server.get_service_url('provider_litserve')`` + ``/v1``.
    """
    api = embedding.api
    provider = validate_platform_provider_for_capability(embedding.provider, AICapability.EMBEDDING)

    explicit = api.base_url
    if explicit is not None and str(explicit).strip():
        bu = normalize_openai_v1_base_url(str(explicit).strip())
    else:
        bu = default_embedding_base_url(provider, llm, litserve_v1_base_url)

    return RagEmbeddingRuntime(
        cost_origin="platform",
        provider=provider,
        model=api.model,
        dimension=api.dimension,
        base_url=bu,
        mrl_output_dimension=api.mrl_output_dimension,
        query_instruction=api.query_instruction,
    )
