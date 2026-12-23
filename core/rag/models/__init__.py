"""Таблицы platform_rag и публичные контракты RAG."""

from core.rag.models.contracts import (
    RAGChunk,
    RAGCleanupExpiredDocumentsTickResult,
    RAGCleanupOrphanCompanyChunksTickResult,
    RAGDocument,
    RAGDocumentContent,
    RAGFileSelections,
    RAGGlobalSearchRequest,
    RAGIngestTextResponse,
    RAGMetadata,
    RAGMetadataFilter,
    RAGNamespace,
    RAGNamespaceSearchRequest,
    RAGReembedTickResult,
    RAGSearchOptions,
    RAGSearchResult,
)
from core.rag.models.processing_status import DocumentProcessingStatus
from core.rag.models.vector_document import ReembedChunk, VectorDocument

__all__ = [
    "DocumentProcessingStatus",
    "RAGChunk",
    "RAGCleanupExpiredDocumentsTickResult",
    "RAGCleanupOrphanCompanyChunksTickResult",
    "RAGDocument",
    "RAGDocumentContent",
    "RAGFileSelections",
    "RAGGlobalSearchRequest",
    "RAGIngestTextResponse",
    "RAGMetadata",
    "RAGMetadataFilter",
    "RAGNamespace",
    "RAGNamespaceSearchRequest",
    "RAGReembedTickResult",
    "RAGSearchOptions",
    "RAGSearchResult",
    "ReembedChunk",
    "VectorDocument",
]
