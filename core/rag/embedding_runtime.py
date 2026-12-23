"""Модель и параметры векторного пространства для pgvector."""

from __future__ import annotations

from typing import TYPE_CHECKING

from core.ai.models.contracts import AICostOrigin
from core.models.embedding_space import EmbeddingSpace

if TYPE_CHECKING:
    from core.config.models import EmbeddingConfig


class RagEmbeddingRuntime(EmbeddingSpace):
    """Идентичность векторов и стоимость. Транспорт определяет Router."""

    cost_origin: AICostOrigin
    query_instruction: str | None = None


def resolve_rag_embedding_runtime(embedding: EmbeddingConfig) -> RagEmbeddingRuntime:
    api = embedding.api
    return RagEmbeddingRuntime(
        cost_origin="platform",
        provider=embedding.provider,
        model=api.model,
        dimension=api.dimension,
        mrl_output_dimension=api.mrl_output_dimension,
        query_instruction=api.query_instruction,
    )
