"""Каталог событий RAG на шине `platform:events`."""

from __future__ import annotations

from pydantic import BaseModel

from apps.rag.file_scope import visible_statuses
from core.authz.service import AuthzService
from core.context import require_active_company, require_context
from core.events import publish_event_to_user, register_platform_event
from core.rag.models import DocumentProcessingStatus

RAG_DOCUMENT_STATUS_UPDATED = "rag/document/status_updated"


class RagDocumentStatusUpdatedEventPayload(BaseModel):
    """Payload `rag/document/status_updated`."""

    document_id: str
    namespace_id: str
    company_id: str
    status: str
    document_name: str | None = None
    chunks_count: int | None = None


register_platform_event(
    RAG_DOCUMENT_STATUS_UPDATED,
    RagDocumentStatusUpdatedEventPayload,
    description="Смена статуса индексации RAG-документа (pending/processing/completed/failed).",
)


async def publish_rag_document_status_updated(task_id: str, authz: AuthzService) -> None:
    """Notify only the initiating user while the source and task are current."""
    row = await DocumentProcessingStatus.by_task_id(task_id)
    if row is None or not await visible_statuses([row], authz):
        return
    company_id = require_active_company().company_id
    payload = RagDocumentStatusUpdatedEventPayload(
        document_id=row.document_id,
        namespace_id=row.namespace_id,
        company_id=company_id,
        status=row.status,
        document_name=row.document_name,
        chunks_count=row.chunks_count,
    )
    await publish_event_to_user(
        require_context().user.user_id,
        RAG_DOCUMENT_STATUS_UPDATED,
        payload.model_dump(mode="json"),
        company_id=company_id,
    )


__all__ = [
    "RAG_DOCUMENT_STATUS_UPDATED",
    "RagDocumentStatusUpdatedEventPayload",
    "publish_rag_document_status_updated",
]
