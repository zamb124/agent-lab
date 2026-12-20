"""Pydantic input models for RagClient and Flows RAG tools / code_node SDK."""

from __future__ import annotations

from pydantic import Field

from core.errors.boundary import InvalidOperationArguments
from core.models import StrictBaseModel
from core.rag.models import RAGFileSelections, RAGMetadata, RAGMetadataFilter
from core.rag_indexing_schema import SearchChannelsDefaults
from core.scopes import combine_rag_filters

RAG_STATUS_BATCH_SIZE = 500


class RagEmptyArgs(StrictBaseModel):
    """No kwargs."""


class RagCreateNamespaceArgs(StrictBaseModel):
    name: str = Field(..., min_length=1, description="Имя нового namespace внутри компании.")
    description: str | None = Field(
        None,
        description="Описание; можно не передавать.",
    )
    provider: str | None = Field(None, description="RAG provider override; опционально.")


class RagAddTextArgs(StrictBaseModel):
    namespace_id: str = Field(..., min_length=1, description="Имя существующего namespace.")
    collection_id: str = Field(
        ...,
        min_length=1,
        description="Подкорпус внутри namespace; кладётся в metadata.collection_id.",
    )
    text: str = Field(..., min_length=1, description="Текст для индексации.")
    document_name: str | None = Field(None, description="Имя документа; опционально.")
    metadata: RAGMetadata | None = Field(
        None,
        description="Метаданные документа (объект JSON); опционально.",
    )
    document_id: str | None = Field(
        None,
        description="Явный id документа для идемпотентной перезаписи; опционально.",
    )
    provider: str | None = Field(None, description="RAG provider override; опционально.")


class RagIndexFileArgs(StrictBaseModel):
    namespace_id: str = Field(..., min_length=1)
    file_id: str = Field(..., min_length=1)
    metadata: RAGMetadata
    document_name: str | None = None
    provider: str | None = None


class RagDocumentIdArgs(StrictBaseModel):
    namespace_id: str = Field(..., min_length=1)
    document_id: str = Field(..., min_length=1)


class RagNamespaceDocumentArgs(RagDocumentIdArgs):
    provider: str | None = None


class RagDeleteNamespaceArgs(StrictBaseModel):
    namespace_id: str = Field(..., min_length=1)
    provider: str | None = None


class RagDocumentIdsArgs(StrictBaseModel):
    namespace_id: str = Field(..., min_length=1)
    document_ids: list[str] = Field(..., min_length=1, max_length=RAG_STATUS_BATCH_SIZE)


class RagRetrievalOptions(StrictBaseModel):
    channels: SearchChannelsDefaults | None = Field(
        None,
        description="Каналы гибридного поиска (semantic/lexical); как у REST SearchRequest.",
    )
    rrf_k: int | None = Field(None, ge=1, description="Параметр RRF; опционально.")
    per_channel_top_k: int | None = Field(
        None,
        ge=1,
        description="Верхняя граница кандидатов на канал; опционально.",
    )
    rerank: bool | None = Field(
        None,
        description="Включить пост-retrieval реранк; None — дефолты сервера/профиля.",
    )
    rerank_max_candidates: int | None = Field(
        None,
        ge=1,
        description="Верхняя граница кандидатов, отправляемых в реранкер; опционально.",
    )
    retrieval: bool | None = Field(
        None,
        description="Флаг retrieval в теле поиска; семантика на стороне провайдера.",
    )
    freshness_weight: float | None = Field(
        None,
        ge=0.0,
        le=1.0,
        description="Вес freshness decay в итоговом скоре (0..1); None/0 — выключено.",
    )
    freshness_half_life_days: float | None = Field(
        None,
        gt=0.0,
        description="Период полураспада freshness decay в днях; опционально.",
    )


def collection_search_filter(
    filters: RAGMetadataFilter | None, collection_id: str | None, refs: RAGFileSelections | None
) -> RAGMetadataFilter | None:
    """Flows and the SDK must never silently widen a search to the whole namespace."""
    if collection_id is None:
        if not refs:
            raise InvalidOperationArguments("Select a collection or files for search")
        return filters
    if filters and "collection_id" in filters and filters["collection_id"] != collection_id:
        raise InvalidOperationArguments("filters.collection_id does not match the collection_id argument")
    if filters and any(key.startswith("$") for key in filters):
        return combine_rag_filters(filters, {"collection_id": collection_id})
    return {**(filters or {}), "collection_id": collection_id}


class RagSearchArgs(RagRetrievalOptions):
    namespace_id: str = Field(
        ...,
        min_length=1,
        description="Имя namespace, в который уже загружали документы (как при rag_create_namespace / rag_add_text).",
    )
    collection_id: str | None = Field(
        None, min_length=1, description="Коллекция для поиска. Можно пропустить, если выбраны файлы.",
    )
    refs: RAGFileSelections | None = Field(
        None, description="Искать только в указанных файлах. Можно уточнить версию и диапазон страниц.",
    )
    query: str = Field(
        ...,
        min_length=1,
        description="Запрос естественным языком по смыслу фрагментов в этом namespace.",
    )
    limit: int = Field(5, ge=1, le=100, description="Максимум фрагментов в ответе (разумно 3–20).")
    filters: RAGMetadataFilter | None = Field(None, description="Фильтры по metadata; опционально.")
    provider: str | None = Field(None, description="RAG provider override; опционально.")


class RagGlobalSearchArgs(RagRetrievalOptions):
    refs: RAGFileSelections | None = None
    namespace_ids: list[str] = Field(..., min_length=1)
    query: str = Field(..., min_length=1)
    limit: int = Field(5, ge=1, le=100)
    filters: RAGMetadataFilter | None = None
    provider: str | None = None
