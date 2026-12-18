"""
Типизированный клиент RAG API поверх ServiceClient (межсервисные вызовы, тулы flows).
"""

from __future__ import annotations

from urllib.parse import quote

from core.clients.rag_models import RagSearchArgs, collection_search_filter
from core.clients.service_client import ServiceClient
from core.rag.models import (
    RAGDocument,
    RAGDocumentContent,
    RAGFileSelections,
    RAGIngestTextResponse,
    RAGMetadata,
    RAGMetadataFilter,
    RAGSearchOptions,
)
from core.rag.rag_http_namespace_search import (
    RAG_API_V1_PREFIX,
    build_namespace_search_json_body,
    build_namespace_search_path,
    merge_search_request_options,
)
from core.rag_indexing_schema import SearchChannelsDefaults
from core.types import JsonObject, JsonValue, require_json_object


def _json_object_response(value: JsonValue, *, operation: str) -> JsonObject:
    return require_json_object(value, f"RAG {operation} response")


class RagClient:
    """HTTP-клиент к сервису rag; контекст пользователя/компании — из заголовков ServiceClient."""

    def __init__(self, service_client: ServiceClient) -> None:
        self._http: ServiceClient = service_client

    @staticmethod
    def files_download_url_path(document_id: str) -> str:
        """Относительный URL скачивания файла документа (как в ответах RAG API)."""
        return f"{RAG_API_V1_PREFIX}/files/download/{document_id}"

    async def create_namespace(
        self,
        name: str,
        description: str | None = None,
        *,
        provider: str | None = None,
    ) -> JsonObject:
        params: dict[str, str] = {}
        if provider is not None:
            params["provider"] = provider
        body: JsonObject = {"name": name}
        if description is not None:
            body["description"] = description
        return _json_object_response(
            await self._http.post(
                "rag",
                f"{RAG_API_V1_PREFIX}/namespaces",
                json=body,
                params=params or None,
            ),
            operation="create_namespace",
        )

    async def list_documents(self, namespace_id: str, *, limit: int = 200) -> list[RAGDocument]:
        """Все документы namespace. Страницы идут, пока offset не догонит total."""
        if limit < 1 or limit > 1000:
            raise ValueError("limit must be 1..1000")
        collected: list[RAGDocument] = []
        offset = 0
        seg = quote(namespace_id, safe="")
        while True:
            payload = _json_object_response(
                await self._http.get(
                    "rag",
                    f"{RAG_API_V1_PREFIX}/namespaces/{seg}/documents",
                    params={"offset": str(offset), "limit": str(limit)},
                ),
                operation="list_documents",
            )
            raw_items = payload.get("items")
            if not isinstance(raw_items, list):
                raise ValueError("RAG list_documents items must be a list")
            page = [RAGDocument.model_validate(item) for item in raw_items]
            total = payload.get("total")
            if not isinstance(total, int):
                raise ValueError("RAG list_documents total must be an int")
            collected.extend(page)
            offset += len(page)
            if len(page) == 0 or offset >= total:
                return collected

    async def ingest_text(
        self,
        namespace_id: str,
        text: str,
        *,
        document_name: str | None = None,
        metadata: RAGMetadata | None = None,
        document_id: str | None = None,
        provider: str | None = None,
    ) -> RAGIngestTextResponse:
        params: dict[str, str] = {}
        if provider is not None:
            params["provider"] = provider
        body: JsonObject = {"text": text}
        if document_name is not None:
            body["document_name"] = document_name
        if metadata is not None:
            body["metadata"] = metadata
        if document_id is not None:
            body["document_id"] = document_id
        seg = quote(namespace_id, safe="")
        response = await self._http.post(
            "rag",
            f"{RAG_API_V1_PREFIX}/namespaces/{seg}/ingest-text",
            json=body,
            params=params or None,
        )
        return RAGIngestTextResponse.model_validate(
            _json_object_response(
                response,
                operation="ingest_text",
            )
        )

    async def index_file(
        self,
        namespace_id: str,
        file_id: str,
        *,
        metadata: RAGMetadata,
        document_name: str | None = None,
        provider: str | None = None,
    ) -> JsonObject:
        seg = quote(namespace_id, safe="")
        path = f"{RAG_API_V1_PREFIX}/namespaces/{seg}/documents/index-file"
        params: dict[str, str] | None = {"provider": provider} if provider is not None else None
        body: JsonObject = {"file_id": file_id, "metadata": metadata}
        if document_name is not None:
            body["document_name"] = document_name
        return _json_object_response(
            await self._http.post(
                "rag",
                path,
                json=body,
                params=params,
            ),
            operation="index_file",
        )

    async def delete_namespace_document(
        self,
        namespace_id: str,
        document_id: str,
        *,
        provider: str | None = None,
    ) -> JsonValue:
        seg = quote(namespace_id, safe="")
        path = f"{RAG_API_V1_PREFIX}/namespaces/{seg}/documents/{document_id}"
        params: dict[str, str] | None = {"provider": provider} if provider is not None else None
        return await self._http.delete("rag", path, params=params)

    async def delete_document_index(
        self,
        namespace_id: str,
        document_id: str,
        *,
        provider: str | None = None,
    ) -> JsonValue:
        seg = quote(namespace_id, safe="")
        path = (
            f"{RAG_API_V1_PREFIX}/namespaces/{seg}/documents/"
            f"{quote(document_id, safe='')}/index"
        )
        params: dict[str, str] | None = {"provider": provider} if provider is not None else None
        return await self._http.delete("rag", path, params=params)

    async def delete_namespace(
        self,
        namespace_id: str,
        *,
        provider: str | None = None,
    ) -> JsonObject:
        seg = quote(namespace_id, safe="")
        path = f"{RAG_API_V1_PREFIX}/namespaces/{seg}"
        params: dict[str, str] | None = {"provider": provider} if provider is not None else None
        return _json_object_response(
            await self._http.delete("rag", path, params=params),
            operation="delete_namespace",
        )

    async def get_document_processing_status(self, namespace_id: str, document_id: str) -> JsonObject:
        seg = quote(namespace_id, safe="")
        path = f"{RAG_API_V1_PREFIX}/namespaces/{seg}/documents/{quote(document_id, safe='')}/status"
        out = await self._http.get("rag", path)
        return _json_object_response(out, operation="get_document_processing_status")

    async def get_documents_processing_statuses(
        self,
        namespace_id: str,
        document_ids: list[str],
    ) -> dict[str, JsonObject | None]:
        """Batch-статусы; отсутствующий document_id → None."""
        if not document_ids:
            return {}
        path = f"{RAG_API_V1_PREFIX}/documents/statuses"
        out = _json_object_response(
            await self._http.post("rag", path, json={"namespace_id": namespace_id, "document_ids": document_ids}),
            operation="get_documents_processing_statuses",
        )
        raw_statuses = out.get("statuses")
        if not isinstance(raw_statuses, dict):
            raise ValueError("RAG get_documents_processing_statuses.response.statuses must be an object")
        result: dict[str, JsonObject | None] = {}
        for document_id, status_payload in raw_statuses.items():
            if document_id.strip() == "":
                raise ValueError("RAG statuses keys must be non-empty strings")
            if status_payload is None:
                result[document_id] = None
                continue
            result[document_id] = require_json_object(
                status_payload,
                f"RAG get_documents_processing_statuses.statuses[{document_id}]",
            )
        return result

    async def get_search_defaults(self) -> RAGSearchOptions:
        """Platform retrieval defaults (`GET /rag/api/v1/search-defaults`)."""
        response = await self._http.get("rag", f"{RAG_API_V1_PREFIX}/search-defaults")
        return RAGSearchOptions.model_validate(
            _json_object_response(response, operation="get_search_defaults")
        )

    async def get_namespace_document_content(
        self,
        namespace_id: str,
        document_id: str,
        *,
        provider: str | None = None,
    ) -> RAGDocumentContent:
        seg = quote(namespace_id, safe="")
        path = f"{RAG_API_V1_PREFIX}/namespaces/{seg}/documents/{quote(document_id, safe='')}/content"
        params: dict[str, str] | None = {"provider": provider} if provider is not None else None
        response = await self._http.get("rag", path, params=params)
        return RAGDocumentContent.model_validate(
            _json_object_response(response, operation="get_namespace_document_content")
        )

    def _pack_search_options(
        self,
        *,
        channels: SearchChannelsDefaults | dict[str, bool] | None = None,
        rrf_k: int | None = None,
        per_channel_top_k: int | None = None,
        rerank: bool | None = None,
        rerank_max_candidates: int | None = None,
        retrieval: bool | None = None,
        freshness_weight: float | None = None,
        freshness_half_life_days: float | None = None,
    ) -> RAGSearchOptions | None:
        channels_model = (
            SearchChannelsDefaults.model_validate(channels)
            if channels is not None
            else None
        )
        raw = RAGSearchOptions(
            channels=channels_model,
            rrf_k=rrf_k,
            per_channel_top_k=per_channel_top_k,
            rerank=rerank,
            rerank_max_candidates=rerank_max_candidates,
            retrieval=retrieval,
            freshness_weight=freshness_weight,
            freshness_half_life_days=freshness_half_life_days,
        )
        return merge_search_request_options(None, raw)

    async def search_selected(self, args: RagSearchArgs) -> JsonObject:
        """Common collection and file selection contract for tools and SDK calls."""
        return await self.search(
            args.namespace_id,
            args.query,
            limit=args.limit,
            filters=collection_search_filter(args.filters, args.collection_id, args.refs),
            refs=args.refs,
            provider=args.provider,
            channels=args.channels,
            rrf_k=args.rrf_k,
            per_channel_top_k=args.per_channel_top_k,
            rerank=args.rerank,
            rerank_max_candidates=args.rerank_max_candidates,
            retrieval=args.retrieval,
            freshness_weight=args.freshness_weight,
            freshness_half_life_days=args.freshness_half_life_days,
        )

    async def search(
        self,
        namespace_id: str,
        query: str,
        *,
        limit: int = 5,
        filters: RAGMetadataFilter | None = None,
        refs: RAGFileSelections | None = None,
        provider: str | None = None,
        channels: SearchChannelsDefaults | dict[str, bool] | None = None,
        rrf_k: int | None = None,
        per_channel_top_k: int | None = None,
        rerank: bool | None = None,
        rerank_max_candidates: int | None = None,
        retrieval: bool | None = None,
        freshness_weight: float | None = None,
        freshness_half_life_days: float | None = None,
        timeout: float | None = None,
    ) -> JsonObject:
        merged_opts = self._pack_search_options(
            channels=channels,
            rrf_k=rrf_k,
            per_channel_top_k=per_channel_top_k,
            rerank=rerank,
            rerank_max_candidates=rerank_max_candidates,
            retrieval=retrieval,
            freshness_weight=freshness_weight,
            freshness_half_life_days=freshness_half_life_days,
        )
        body = build_namespace_search_json_body(
            query=query,
            limit=limit,
            filters=filters,
            refs=refs,
            merged_search_options=merged_opts,
        )
        path = build_namespace_search_path(namespace_id, provider=provider)
        if timeout is None:
            response = await self._http.post("rag", path, json=body)
        else:
            response = await self._http.post("rag", path, json=body, timeout=timeout)
        return _json_object_response(response, operation="search")

    async def global_search(
        self,
        namespace_ids: list[str],
        query: str,
        *,
        limit: int = 5,
        provider: str | None = None,
        filters: RAGMetadataFilter | None = None,
        refs: RAGFileSelections | None = None,
        channels: SearchChannelsDefaults | dict[str, bool] | None = None,
        rrf_k: int | None = None,
        per_channel_top_k: int | None = None,
        rerank: bool | None = None,
        rerank_max_candidates: int | None = None,
        retrieval: bool | None = None,
        freshness_weight: float | None = None,
        freshness_half_life_days: float | None = None,
    ) -> JsonObject:
        params: dict[str, str] = {}
        if provider is not None:
            params["provider"] = provider
        merged_opts = self._pack_search_options(
            channels=channels,
            rrf_k=rrf_k,
            per_channel_top_k=per_channel_top_k,
            rerank=rerank,
            rerank_max_candidates=rerank_max_candidates,
            retrieval=retrieval,
            freshness_weight=freshness_weight,
            freshness_half_life_days=freshness_half_life_days,
        )
        body = build_namespace_search_json_body(
            query=query,
            limit=limit,
            filters=filters,
            refs=refs,
            merged_search_options=merged_opts,
        )
        body["namespace_ids"] = namespace_ids
        return _json_object_response(
            await self._http.post(
                "rag",
                f"{RAG_API_V1_PREFIX}/search",
                json=body,
                params=params or None,
            ),
            operation="global_search",
        )
