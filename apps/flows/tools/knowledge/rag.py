"""
Платформенные тулы RAG: HTTP к сервису rag через RagClient (контекст компании только на сервере).
"""

from __future__ import annotations

from apps.flows.src.tools.decorator import tool
from core.clients.rag_client import RagClient
from core.clients.rag_models import RagAddTextArgs, RagCreateNamespaceArgs, RagSearchArgs
from core.rag.models import RAGMetadata, RAGMetadataFilter
from core.rag_indexing_schema import SearchChannelsDefaults
from core.types import JsonObject, require_json_object

_RAG_CREATE_NAMESPACE_DESCRIPTION = """
Регистрирует новое пространство имён (namespace) для документов RAG в текущей компании.

Ответ: поля API (name, company_id, description, is_default и т.д. — как в POST /rag/api/v1/namespaces).
Ошибки HTTP/ServiceClient пробрасываются.

Параметры:
- name (строка): уникальное имя namespace внутри компании (как правило латиница, цифры, подчёркивание).
- description (строка, опционально): человекочитаемое описание.

Когда вызывать: нужно отдельное хранилище знаний под задачу; дальше в него клади текст через rag_add_text и ищи через rag_search.
""".strip()

_RAG_ADD_TEXT_DESCRIPTION = """
Добавляет в указанный RAG-namespace текст как один документ (синхронная индексация, без загрузки файла).

Компания и права проверяются на сервере: namespace должен быть создан для текущей компании (например через rag_create_namespace или UI RAG).

Ответ: document_id, document_name, namespace_id, status, provider.
Ошибки HTTP/ServiceClient пробрасываются.

Параметры:
- namespace_id (строка): имя существующего namespace (то же значение, что поле name при создании).
- collection_id (строка): обязательный тег подкорпуса внутри namespace; попадает в metadata.collection_id (не передавай другое значение в metadata для этого ключа).
- text (строка): полный текст для индексации (не пустой после trim).
- document_name (строка, опционально): логическое имя документа; если не задано, сервер сгенерирует.
- metadata (объект, опционально): плоские или вложенные метаданные (ограничены размером и глубиной на API).
- document_id (строка, опционально): если задан, совпадает с идентификатором документа при повторной загрузке (перезапись чанков того же id).

Когда вызывать: нужно положить в базу знаний фрагмент текста (заметка, выжимка, инструкция) для последующего семантического поиска.
""".strip()

_RAG_SEARCH_DESCRIPTION = """
Семантический поиск по уже проиндексированным документам в указанном namespace.

Ответ: results (массив фрагментов: content, score, document_id, document_name, namespace, page_index, page_label, heading_trail, files, split, attributes), query, namespace_id, provider.
Ошибки HTTP/ServiceClient пробрасываются.

Параметры:
- namespace_id (строка): имя namespace, зарегистрированного для компании.
- collection_id (строка): обязательный тег подкорпуса; мерджится в filters.collection_id для ограничения выдачи документами этой коллекции.
- query (строка): запрос естественным языком.
- limit (целое, по умолчанию 5): максимум результатов (разумно 3–20).
- filters (объект, опционально): дополнительные фильтры по metadata на стороне провайдера; collection_id вшивается поверх.
- channels/rrf_k/per_channel_top_k (опционально): гибридный поиск semantic+lexical с RRF-слиянием.
- rerank/rerank_max_candidates (опционально): пост-retrieval реранк кросс-энкодером и кап кандидатов.
- freshness_weight/freshness_half_life_days (опционально): множитель свежести документов (экспоненциальный decay по возрасту).

Когда вызывать: нужно найти релевантные куски из ранее добавленных в RAG текстов.
""".strip()


@tool(
    name="rag_create_namespace",
    description=_RAG_CREATE_NAMESPACE_DESCRIPTION,
    tags=["knowledge"],
    parameters_model=RagCreateNamespaceArgs,
)
async def rag_create_namespace(
    name: str,
    description: str | None = None,
    provider: str | None = None,
    *,
    rag_client: RagClient,
) -> JsonObject:
    return await rag_client.create_namespace(name, description, provider=provider)


@tool(
    name="rag_add_text",
    description=_RAG_ADD_TEXT_DESCRIPTION,
    tags=["knowledge"],
    parameters_model=RagAddTextArgs,
)
async def rag_add_text(
    namespace_id: str,
    collection_id: str,
    text: str,
    document_name: str | None = None,
    metadata: RAGMetadata | None = None,
    document_id: str | None = None,
    provider: str | None = None,
    *,
    rag_client: RagClient,
) -> JsonObject:
    merged_meta: RAGMetadata = dict(metadata) if metadata is not None else {}
    if "collection_id" in merged_meta and merged_meta["collection_id"] != collection_id:
        raise ValueError(
            "metadata.collection_id does not match the collection_id argument",
        )
    merged_meta["collection_id"] = collection_id
    raw = await rag_client.ingest_text(
        namespace_id,
        text,
        document_name=document_name,
        metadata=merged_meta,
        document_id=document_id,
        provider=provider,
    )
    return require_json_object(raw.model_dump(mode="json"), "rag_add_text")


@tool(
    name="rag_search",
    description=_RAG_SEARCH_DESCRIPTION,
    tags=["knowledge"],
    parameters_model=RagSearchArgs,
)
async def rag_search(
    namespace_id: str,
    collection_id: str,
    query: str,
    limit: int = 5,
    filters: RAGMetadataFilter | None = None,
    channels: SearchChannelsDefaults | None = None,
    rrf_k: int | None = None,
    per_channel_top_k: int | None = None,
    rerank: bool | None = None,
    rerank_max_candidates: int | None = None,
    retrieval: bool | None = None,
    freshness_weight: float | None = None,
    provider: str | None = None,
    freshness_half_life_days: float | None = None,
    *,
    rag_client: RagClient,
) -> JsonObject:
    merged_filters: RAGMetadataFilter = dict(filters) if filters is not None else {}
    if "collection_id" in merged_filters and merged_filters["collection_id"] != collection_id:
        raise ValueError(
            "filters.collection_id does not match the collection_id argument",
        )
    merged_filters["collection_id"] = collection_id
    return await rag_client.search(
        namespace_id,
        query,
        limit=limit,
        filters=merged_filters,
        channels=channels,
        rrf_k=rrf_k,
        per_channel_top_k=per_channel_top_k,
        rerank=rerank,
        rerank_max_candidates=rerank_max_candidates,
        retrieval=retrieval,
        freshness_weight=freshness_weight,
        freshness_half_life_days=freshness_half_life_days,
        provider=provider,
    )
