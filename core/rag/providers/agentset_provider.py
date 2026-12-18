"""
RAG провайдер на базе Agentset.ai.

Документация: https://docs.agentset.ai/api-reference/introduction
"""

from collections.abc import AsyncIterator
from typing import cast as type_cast
from typing import override

import httpx2

from core.config import get_settings
from core.config.models import RAGProviderConfig
from core.files.object_store.gate import FileHandle
from core.http import ProxyStrategy, get_httpx_client
from core.http.client import SmartProxyClient
from core.logging import get_logger
from core.rag.models import (
    RAGDocument,
    RAGDocumentContent,
    RAGMetadata,
    RAGMetadataFilter,
    RAGNamespace,
    RAGSearchOptions,
    RAGSearchResult,
)
from core.rag.ttl import ensure_ttl_seconds_in_metadata
from core.rag.upload_profile_binding import UploadProfileBinding
from core.types import JsonObject, JsonValue, require_json_object

# Object storage для RAG — через FileGate / BaseRAGProvider
from core.utils.slug import slugify

from ..base_provider import BaseRAGProvider, validate_metadata_filters

logger = get_logger(__name__)


def _agentset_json_object(response: httpx2.Response, field_name: str) -> JsonObject:
    return require_json_object(type_cast(JsonValue, response.json()), field_name)


class AgentsetRAGProvider(BaseRAGProvider):
    """RAG провайдер на базе Agentset.ai"""

    def __init__(self, config: RAGProviderConfig) -> None:
        super().__init__(config)

        api_key = config.api_key
        if not api_key:
            raise ValueError('api_key is required for the Agentset provider')
        self.api_key: str = api_key

        self.base_url: str = (config.base_url or "https://api.agentset.ai").rstrip("/")
        self.timeout: int = config.timeout

        self._client: SmartProxyClient = get_httpx_client(
            timeout=self.timeout,
            strategy=ProxyStrategy.SMART,
            base_url=self.base_url,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json"
            }
        )

        logger.info("rag.agentset.initialized", base_url=self.base_url)

    @property
    @override
    def provider_name(self) -> str:
        return "agentset"

    @override
    async def close(self) -> None:
        await self._client.aclose()

    @override
    async def create_namespace(
        self,
        name: str,
        description: str | None = None,
    ) -> RAGNamespace:
        """
        Создает namespace в Agentset.
        Если не указать embeddingConfig - используется managed модель Agentset.

        Аргументы:
            name: Имя namespace (используется как slug если slug не передан)
            description: Описание namespace
        """
        slug = slugify(name, max_length=47, hash_suffix=True)

        payload: JsonObject = {
            "name": name,
            "slug": slug
        }

        logger.info("rag.agentset.namespace_create_started", name=name, slug=slug)

        try:
            response = await self._client.post("/v1/namespace", json=payload)
            _ = response.raise_for_status()
        except httpx2.HTTPStatusError as e:
            if e.response.status_code == 409:
                logger.info("rag.agentset.namespace_exists", name=name, slug=slug)
                namespaces = await self.list_namespaces()
                for ns in namespaces:
                    agentset_data = ns.metadata.get("agentset_data")
                    if not isinstance(agentset_data, dict):
                        continue
                    ns_slug = agentset_data.get("slug")
                    if ns_slug == slug or ns.name == name:
                        logger.info("rag.agentset.namespace_found", name=name, namespace_id=ns.namespace_id)
                        return ns

                raise ValueError(
                    f"Namespace '{name}' already exists but was not found in the list. Try another name."
                )

            error_detail = ""
            try:
                error_body = _agentset_json_object(e.response, "agentset error response")
                error_detail = f" Детали: {error_body}"
            except Exception:
                error_detail = f" Тело ответа: {e.response.text[:500]}"

            raise httpx2.HTTPStatusError(
                f"Failed to create namespace in AgentSet (name='{name}', slug='{slug}'): {e.response.status_code} - {e.response.reason_phrase}{error_detail}",
                request=e.request,
                response=e.response,
            ) from e

        result = _agentset_json_object(response, "agentset create namespace response")
        data_raw = result.get("data", result)
        data = require_json_object(data_raw, "agentset create namespace data")

        logger.info("rag.agentset.namespace_created", name=name, namespace_id=data.get("id"))

        return RAGNamespace.model_validate(
            {
                "namespace_id": data["id"],
                "name": data["name"],
                "created_at": data.get("createdAt"),
                "metadata": {"agentset_data": data, "slug": data.get("slug")},
            }
        )

    @override
    async def get_namespace(self, namespace_id: str) -> RAGNamespace | None:
        """Получает namespace из Agentset"""
        response = await self._client.get(f"/v1/namespace/{namespace_id}")

        # Agentset возвращает 401 для чужих/несуществующих namespace (защита от перебора ID)
        if response.status_code in (404, 401):
            return None

        _ = response.raise_for_status()
        result = _agentset_json_object(response, "agentset get namespace response")
        data_raw = result.get("data", result)
        data = require_json_object(data_raw, "agentset get namespace data")

        return RAGNamespace.model_validate(
            {
                "namespace_id": data["id"],
                "name": data["name"],
                "document_count": data.get("documentCount", 0),
                "created_at": data.get("createdAt"),
                "metadata": {"agentset_data": data},
            }
        )

    @override
    async def list_namespaces(self) -> list[RAGNamespace]:
        """Список namespaces"""
        response = await self._client.get("/v1/namespace")
        _ = response.raise_for_status()

        result = _agentset_json_object(response, "agentset list namespaces response")
        items_raw = result.get("data")
        if not isinstance(items_raw, list):
            raise ValueError("agentset list namespaces data must be an array")
        items = [require_json_object(item, "agentset namespace item") for item in items_raw]

        return [
            RAGNamespace.model_validate(
                {
                    "namespace_id": item["id"],
                    "name": item["name"],
                    "document_count": item.get("documentCount", 0),
                    "created_at": item.get("createdAt"),
                    "metadata": {"agentset_data": item},
                }
            )
            for item in items
        ]

    @override
    async def delete_namespace(self, namespace_id: str) -> bool:
        """Удаляет namespace"""
        response = await self._client.delete(f"/v1/namespace/{namespace_id}")

        # Agentset возвращает 401 для чужих/несуществующих namespace
        if response.status_code in (404, 401):
            return False

        # 422/500 - баг Agentset с полем createdAt (expected date, received string)
        if response.status_code in (422, 500):
            logger.warning("rag.agentset.namespace_delete_failed", namespace_id=namespace_id, response_text=response.text)
            return False

        _ = response.raise_for_status()
        logger.info("rag.agentset.namespace_deleted", namespace_id=namespace_id)
        return True

    async def _create_ingest_job_from_url(
        self,
        namespace_id: str,
        file_url: str,
        document_name: str,
        metadata: RAGMetadata | None
    ) -> JsonObject:
        """
        Создает ingest job из URL файла.

        Кодируем file_id в name для последующего восстановления:
        name = "{file_id}::{original_filename}"
        """
        file_id = metadata.get("file_id") if metadata else None

        if isinstance(file_id, str) and file_id:
            encoded_name = f"{file_id}::{document_name}"
        else:
            encoded_name = document_name

        payload: JsonObject = {
            "payload": {
                "type": "FILE",
                "fileUrl": file_url,
                "name": encoded_name
            }
        }

        if metadata:
            payload["config"] = {"metadata": metadata}

        response = await self._client.post(f"/v1/namespace/{namespace_id}/ingest-jobs", json=payload)
        _ = response.raise_for_status()

        result = _agentset_json_object(response, "agentset ingest job response")
        data_raw = result.get("data", result)
        data = require_json_object(data_raw, "agentset ingest job data")

        logger.info("rag.agentset.ingest_job_created", name=encoded_name)

        return data

    @override
    async def index_file(
        self,
        namespace_id: str,
        source: FileHandle,
        document_name: str | None = None,
        metadata: RAGMetadata | None = None,
        *,
        upload_profile: UploadProfileBinding | None = None,
    ) -> RAGDocument:
        if upload_profile is not None:
            raise ValueError('upload_profile is supported only by the pgvector provider')

        doc_metadata = ensure_ttl_seconds_in_metadata(
            dict(metadata or {}),
            default_ttl_seconds=get_settings().rag.ttl.default_ttl_seconds,
        )
        doc_metadata["file_id"] = source.record.file_id
        signed_url = await source.signed_read_url(expiration=86400)
        doc_name = document_name or source.record.original_name
        ingest_data = await self._create_ingest_job_from_url(
            namespace_id,
            signed_url,
            doc_name,
            doc_metadata
        )

        logger.info(
            "rag.agentset.document_uploaded",
            document_name=doc_name,
            namespace_id=namespace_id,
        )

        return RAGDocument.model_validate(
            {
                "document_id": ingest_data["id"],
                "name": doc_name,
                "namespace": namespace_id,
                "status": ingest_data.get("status", "processing"),
                "metadata": doc_metadata,
                "created_at": ingest_data.get("createdAt"),
            }
        )

    @override
    async def upload_document_from_text(
        self,
        namespace_id: str,
        text: str,
        document_name: str | None = None,
        metadata: RAGMetadata | None = None,
    ) -> RAGDocument:
        """
        Загружает текст в Agentset, сначала сохраняя его как файл в S3.
        """
        # Генерируем имя файла
        if document_name and document_name.strip():
            base_name = document_name.strip()
            if '.' in base_name:
                base_name = base_name.rsplit('.', 1)[0]
            filename = base_name
        else:
            text_preview = text.strip()[:40].replace('\n', ' ').replace('\r', ' ')
            filename = text_preview or "text"

        doc_name = document_name or f"text_document_{len(text)}"

        # Загружаем текст в S3 через базовый метод
        stored = await self._store_rag_text(text, namespace_id, filename)

        doc_metadata = ensure_ttl_seconds_in_metadata(
            dict(metadata or {}),
            default_ttl_seconds=get_settings().rag.ttl.default_ttl_seconds,
        )
        doc_metadata.update({
            "original_text_length": len(text),
            "uploaded_via": "text_upload"
        })

        return await self.index_file(
            namespace_id=namespace_id,
            source=stored,
            document_name=doc_name,
            metadata=doc_metadata,
        )

    @override
    async def get_document(
        self,
        namespace_id: str,
        document_id: str
    ) -> RAGDocument | None:
        """Получает информацию о документе"""
        response = await self._client.get(f"/v1/namespace/{namespace_id}/documents/{document_id}")

        # Agentset возвращает 401 для чужих/несуществующих ресурсов
        if response.status_code in (404, 401):
            return None

        _ = response.raise_for_status()
        result = _agentset_json_object(response, "agentset get document response")
        data_raw = result.get("data", result)
        data = require_json_object(data_raw, "agentset get document data")

        return RAGDocument.model_validate(
            {
                "document_id": data["id"],
                "name": data.get("name", ""),
                "namespace": namespace_id,
                "status": data.get("status", "unknown"),
                "metadata": require_json_object(
                    data.get("metadata", {}),
                    "agentset document metadata",
                ),
                "created_at": data.get("createdAt"),
            }
        )

    @override
    async def get_document_content(
        self,
        namespace_id: str,
        document_id: str,
    ) -> RAGDocumentContent | None:
        raise ValueError("agentset provider does not support get_document_content")

    @override
    async def document_pages(
        self, namespace_id: str, *, where: RAGMetadataFilter | None = None, batch_size: int = 100,
    ) -> AsyncIterator[list[RAGDocument]]:
        if where:
            validate_metadata_filters(where)
            raise ValueError("Agentset document listing does not support metadata filters")
        params: dict[str, int | str] = {"perPage": min(batch_size, 100)}
        seen: set[str] = set()
        while True:
            response = await self._client.get(f"/v1/namespace/{namespace_id}/documents", params=params)
            _ = response.raise_for_status()
            result = _agentset_json_object(response, "agentset list documents response")
            items = result.get("data")
            if not isinstance(items, list):
                raise ValueError("agentset list documents data must be an array")
            documents: list[RAGDocument] = []
            for raw in items:
                item = require_json_object(raw, "agentset document")
                config = item.get("config")
                if not isinstance(config, dict) or not isinstance(config.get("metadata"), dict):
                    continue
                data = require_json_object(config["metadata"], "agentset document metadata")
                metadata = {
                    key: data[key] for key in ("file_id", "document_id", "source_checksum", "external_file_owner")
                    if key in data
                }
                name = item.get("name")
                if not isinstance(name, str):
                    continue
                file_id = metadata.get("file_id")
                if isinstance(file_id, str):
                    name = name.removeprefix(f"{file_id}::")
                documents.append(RAGDocument.model_validate({
                    "document_id": item.get("id"), "name": name, "namespace": namespace_id,
                    "status": item.get("status", "unknown"), "metadata": metadata,
                    "created_at": item.get("createdAt"),
                }))
            if documents:
                yield documents
            pagination = require_json_object(result.get("pagination", {}), "agentset document pagination")
            if not pagination.get("hasMore"):
                break
            cursor = pagination.get("nextCursor")
            if not isinstance(cursor, str) or not cursor or cursor in seen:
                raise ValueError("Agentset document cursor did not advance")
            seen.add(cursor)
            params["cursor"] = cursor

    @override
    async def delete_document(
        self,
        namespace_id: str,
        document_id: str
    ) -> bool:
        """Удаляет документ"""
        response = await self._client.delete(f"/v1/namespace/{namespace_id}/documents/{document_id}")

        # Agentset возвращает 401 для чужих/несуществующих ресурсов
        if response.status_code in (404, 401):
            return False

        _ = response.raise_for_status()
        logger.info("rag.agentset.document_deleted", document_id=document_id)
        return True

    @override
    async def search(
        self,
        namespace_id: str,
        query: str,
        limit: int = 5,
        filters: RAGMetadataFilter | None = None,
        search_options: RAGSearchOptions | None = None,
    ) -> list[RAGSearchResult]:
        """Семантический поиск в Agentset"""
        if search_options is not None and search_options.channels is not None and search_options.channels.lexical:
            raise ValueError('Lexical channel and hybrid search (RRF) are supported only by the pgvector provider')
        if search_options is not None and (
            search_options.freshness_weight is not None
            or search_options.freshness_half_life_days is not None
        ):
            raise ValueError('freshness_weight/freshness_half_life_days are supported only by the pgvector provider')

        payload: JsonObject = {
            "query": query,
            "topK": limit,
            "rerank": search_options.rerank if search_options is not None and search_options.rerank is not None else True,
            "includeMetadata": True
        }

        if filters:
            validate_metadata_filters(filters)
            payload["filter"] = filters

        response = await self._client.post(f"/v1/namespace/{namespace_id}/search", json=payload)
        _ = response.raise_for_status()

        result = _agentset_json_object(response, "agentset search response")
        results_raw = result.get("data")
        if not isinstance(results_raw, list):
            raise ValueError("agentset search data must be an array")
        results = [require_json_object(item, "agentset search item") for item in results_raw]

        logger.info("rag.agentset.search_completed", query=query, namespace_id=namespace_id, result_count=len(results))

        hits: list[RAGSearchResult] = []
        for item in results:
            attributes = require_json_object(item.get("metadata", {}), "agentset search metadata")
            source_id = attributes.get("document_id") if attributes.get("external_file_owner") == "peer" else None
            hits.append(
                RAGSearchResult.model_validate(
                    {
                        "content": item.get("text", ""),
                        "score": item.get("score", 0.0),
                        "document_id": source_id or item.get("id", ""),
                        "document_name": attributes.get("filename", ""),
                        "page_index": attributes.get("page_index"),
                        "page_label": attributes.get("page_label"),
                        "attributes": attributes,
                        "namespace": namespace_id,
                        "chunk_id": item.get("id", ""),
                    }
                )
            )
        return hits
