"""Таблицы platform_rag и публичные контракты RAG."""

from core.rag.models.contracts import (
    RAGChunk,
    RAGCleanupExpiredDocumentsTickResult,
    RAGCleanupNamespaceTaskResult,
    RAGCleanupOrphanCompanyChunksTickResult,
    RAGDocument,
    RAGDocumentContent,
    RAGGlobalSearchRequest,
    RAGIngestTextResponse,
    RAGListedDocumentTaskItem,
    RAGMetadata,
    RAGMetadataFilter,
    RAGNamespace,
    RAGNamespaceSearchRequest,
    RAGReembedTickResult,
    RAGReindexDocumentTaskResult,
    RAGSearchOptions,
    RAGSearchResult,
)
from core.rag.models.processing_status import DocumentProcessingStatus
from core.rag.models.vector_document import VectorDocument

__all__ = [
    "DocumentProcessingStatus",
    "RAGChunk",
    "RAGCleanupExpiredDocumentsTickResult",
    "RAGCleanupNamespaceTaskResult",
    "RAGCleanupOrphanCompanyChunksTickResult",
    "RAGDocument",
    "RAGDocumentContent",
    "RAGGlobalSearchRequest",
    "RAGIngestTextResponse",
    "RAGListedDocumentTaskItem",
    "RAGMetadata",
    "RAGMetadataFilter",
    "RAGNamespace",
    "RAGNamespaceSearchRequest",
    "RAGReembedTickResult",
    "RAGReindexDocumentTaskResult",
    "RAGSearchOptions",
    "RAGSearchResult",
    "VectorDocument",
]
