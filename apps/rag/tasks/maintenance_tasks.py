"""
Tasks для обслуживания и очистки vector_documents.
"""

from datetime import datetime, timezone

from apps.rag.di import Di
from apps.rag.file_scope import owned_by_namespace
from apps.rag.tasks.task_names import (
    RAG_CLEANUP_EXPIRED_DOCUMENTS_TICK,
    RAG_CLEANUP_ORPHAN_COMPANY_CHUNKS_TICK,
    RAG_REEMBED_STALE_DOCUMENTS_TICK,
)
from core.config import get_settings
from core.files.models import FileRecord
from core.logging import get_logger
from core.rag.models import (
    DocumentProcessingStatus,
    RAGCleanupExpiredDocumentsTickResult,
    RAGCleanupOrphanCompanyChunksTickResult,
    RAGReembedTickResult,
)
from core.rag.reembed_stale_documents import execute_reembed_tick
from core.tasks import platform_task

logger = get_logger(__name__)


@platform_task(RAG_CLEANUP_EXPIRED_DOCUMENTS_TICK)
async def rag_cleanup_expired_documents_tick(
    schedule_task_id: str | None = None,
    company_id: str | None = None,
    *,
    di: Di,
) -> RAGCleanupExpiredDocumentsTickResult:
    """
    Удаляет просроченный индекс и только принадлежащий этому namespace оригинал,
    строка ``document_processing_status``, вектора/внешний индекс через провайдер.

    ``company_id`` зарезервирован для будущей изоляции по тенанту; сейчас не применяется.
    """
    _ = company_id
    settings = get_settings()
    ttl_cfg = settings.rag.ttl
    if not ttl_cfg.cleanup_enabled:
        return {
            "skipped": True,
            "schedule_task_id": schedule_task_id,
            "candidates_total": 0,
            "deleted_documents": 0,
            "failed_documents": 0,
        }

    provider = di.rag_provider
    files_service = di.files_service
    now = datetime.now(timezone.utc)

    expired_pairs = await DocumentProcessingStatus.list_expired_namespace_document_pairs_by_completed_at_then_anchor_at_asc(
        utc_now=now,
        limit=ttl_cfg.cleanup_batch_size,
    )

    deleted = 0
    failed = 0
    for namespace_id, document_id in expired_pairs:
        try:
            async with DocumentProcessingStatus.index_transaction(namespace_id, document_id):
                if not await DocumentProcessingStatus.list_expired_namespace_document_pairs_by_completed_at_then_anchor_at_asc(
                    utc_now=now, limit=1, target=(namespace_id, document_id),
                ):
                    continue
                file_record = await FileRecord.get(document_id)
                _ = await provider.delete_document(namespace_id, document_id)
                _ = await DocumentProcessingStatus.remove_for_namespace(namespace_id, document_id)
                if file_record is not None and owned_by_namespace(file_record, namespace_id):
                    _ = await files_service.delete(document_id)
            deleted += 1
        except Exception:
            logger.exception(
                "rag.cleanup_expired.document_failed",
                document_id=document_id,
                namespace_id=namespace_id,
            )
            failed += 1

    logger.info(
        "rag.cleanup_expired.tick_done",
        schedule_task_id=schedule_task_id,
        candidates=len(expired_pairs),
        deleted_documents=deleted,
        failed_documents=failed,
    )

    return {
        "skipped": False,
        "schedule_task_id": schedule_task_id,
        "candidates_total": len(expired_pairs),
        "deleted_documents": deleted,
        "failed_documents": failed,
    }


@platform_task(RAG_REEMBED_STALE_DOCUMENTS_TICK)
async def rag_reembed_stale_documents_tick(
    schedule_task_id: str,
    company_id: str | None = None,
    *,
    di: Di,
) -> RAGReembedTickResult:
    _ = company_id
    return await execute_reembed_tick(
        channel="rag_worker",
        schedule_task_id=schedule_task_id,
        billing_service=di.billing_service,
    )


@platform_task(RAG_CLEANUP_ORPHAN_COMPANY_CHUNKS_TICK)
async def rag_cleanup_orphan_company_chunks_tick(
    schedule_task_id: str,
    company_id: str | None = None,
    *,
    di: Di,
) -> RAGCleanupOrphanCompanyChunksTickResult:
    """
    Батчево удаляет ``vector_documents`` без ``company_id`` (NULL/'').

    Такие строки осиротевшие: биллинг и поиск по тенанту невозможны.
    Cleanup-тик удаляет их, reembed-тик их не обрабатывает.
    """
    _ = company_id
    if not schedule_task_id or not schedule_task_id.strip():
        raise ValueError("rag_cleanup_orphan_company_chunks_tick: schedule_task_id is required")
    settings = get_settings()
    cfg = settings.rag.ttl
    if not cfg.orphan_cleanup_enabled:
        return {
            "skipped": True,
            "schedule_task_id": schedule_task_id,
            "deleted": 0,
        }
    provider = di.rag_provider
    deleted = await provider.delete_orphan_company_chunks(limit=cfg.orphan_cleanup_batch_size)
    logger.info(
        "rag.orphan_cleanup.tick_done",
        schedule_task_id=schedule_task_id,
        batch_size=cfg.orphan_cleanup_batch_size,
        deleted=deleted,
    )
    return {
        "skipped": False,
        "schedule_task_id": schedule_task_id,
        "batch_size": cfg.orphan_cleanup_batch_size,
        "deleted": deleted,
    }
