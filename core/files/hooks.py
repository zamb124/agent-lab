"""Хук индексации файла в RAG после создания."""

from __future__ import annotations

from core.clients.rag_client import RagClient
from core.files.service import RagIndexHook
from core.rag.models import RAGMetadata
from core.types import JsonObject


def rag_index_hook(rag_client: RagClient) -> RagIndexHook:
    """Замыкает процессный RagClient: хук FilesService не создаёт HTTP-клиент."""

    async def index_file(file_id: str, namespace_id: str, metadata: JsonObject | None) -> None:
        rag_metadata: RAGMetadata = metadata if metadata is not None else {}
        _ = await rag_client.index_file(namespace_id, file_id, metadata=rag_metadata)

    return index_file
