"""
Tasks для индексации документов через pgvector.
"""

import core.tracing.attributes as trace_attributes
from apps.rag.di import Di
from apps.rag.events import publish_rag_document_status_updated
from apps.rag.tasks.task_names import (
    RAG_INDEX_FILE,
)
from core.config import get_settings
from core.context import clear_context, set_context
from core.files.object_store.gate import FileGate
from core.files.object_store.principals import SessionPrincipal
from core.logging import get_logger
from core.models.context_models import Context
from core.models.identity_models import Company, User
from core.rag.factory import get_rag_provider
from core.rag.indexable import (
    effective_rag_file_category,
    is_rag_indexable_file_category,
    rag_file_category_for_document_name,
)
from core.rag.models import DocumentProcessingStatus, RAGMetadata
from core.rag.ttl import ensure_ttl_seconds_in_metadata
from core.rag.upload_profile_binding import UploadProfileBinding
from core.tasks import platform_task
from core.tracing.operation_span import traced_operation
from core.types import JsonObject, require_json_object

logger = get_logger(__name__)


async def _embedding_context_for_rag_worker(
    *,
    company_id: str,
    user_id: str,
    workspace_namespace: str,
) -> Context:
    """Загружает полную ``Company`` (вкл. ``metadata.ai_providers``) для воркера.

    Без этого per-company embedding override игнорировался бы в фоне (контекст ходит
    с пустым ``Company.metadata`` → резолвер не видит override).
    """
    cid = str(company_id).strip()
    uid = str(user_id).strip()
    ns = workspace_namespace.strip()
    if not cid:
        raise ValueError("company_id is required for the embeddings context in RAG worker")
    if not uid:
        raise ValueError("user_id is required for the embeddings context in RAG worker")
    if not ns:
        raise ValueError("workspace_namespace is required for the embeddings context in RAG worker")

    company = await Company.get(cid)
    if company is None:
        raise ValueError(f"RAG worker: company {cid!r} not found")
    return Context(
        user=User(user_id=uid, name="RAG worker"),
        active_company=company,
        channel="rag_worker",
        active_namespace=ns,
    )


@platform_task(RAG_INDEX_FILE)
async def index_rag_file_task(
    company_id: str,
    workspace_namespace: str,
    namespace_id: str,
    document_name: str,
    metadata: RAGMetadata,
    provider: str | None = None,
    *,
    di: Di,
) -> JsonObject:
    """
    Одна TaskIQ-задача: индексация файла Documents с конфигом ``rag.document_indexing`` (settings).
    """
    document_id_value = metadata.get("document_id")
    if not isinstance(document_id_value, str) or not document_id_value.strip():
        raise ValueError("metadata.document_id is required")
    document_id = document_id_value.strip()
    task_id = metadata.get("index_task_id")
    if not isinstance(task_id, str) or not task_id:
        raise ValueError("metadata.index_task_id is required")
    superseded: JsonObject = {
        "document_id": document_id, "namespace": namespace_id, "status": "skipped", "reason": "superseded",
    }

    meta_company = metadata.get("company_id")
    if not meta_company or str(meta_company).strip() != str(company_id).strip():
        raise ValueError("metadata.company_id must match the task company_id argument.")

    trace_company_id = metadata.get("company_id")
    trace_user_id = metadata.get("uploaded_by_user_id")
    if not trace_company_id or str(trace_company_id).strip() == "":
        raise ValueError("metadata.company_id is required for rag.worker.index.file.")
    if not trace_user_id or str(trace_user_id).strip() == "":
        raise ValueError("metadata.uploaded_by_user_id is required for rag.worker.index.file.")

    _ = set_context(
        await _embedding_context_for_rag_worker(
            company_id=str(trace_company_id).strip(),
            user_id=str(trace_user_id).strip(),
            workspace_namespace=workspace_namespace,
        )
    )
    try:
        async with traced_operation(
            "rag.worker.index.file",
            event_type="rag.ingest",
            operation_category="rag_ingest",
            resource_type="rag.namespace",
            resource_id=namespace_id,
            extra_attributes={
                trace_attributes.ATTR_TENANT_COMPANY_ID: str(trace_company_id).strip(),
                trace_attributes.ATTR_USER_ID: str(trace_user_id).strip(),
                trace_attributes.ATTR_RAG_STAGE: "index_file",
                "platform.rag.document_name": document_name,
            },
        ):
            settings = get_settings()
            binding = UploadProfileBinding(config=settings.rag.document_indexing)

            if not await DocumentProcessingStatus.mark_processing(document_id, task_id):
                return superseded
            await publish_rag_document_status_updated(task_id, di.authz_service)

            meta_file_category = metadata.get("file_category")
            if isinstance(meta_file_category, str) and meta_file_category.strip() != "":
                resolved_category = effective_rag_file_category(
                    file_category=meta_file_category,
                    document_name=document_name,
                )
            else:
                resolved_category = rag_file_category_for_document_name(document_name)

            if not is_rag_indexable_file_category(resolved_category):
                logger.info(
                    "rag.worker.skip.non.indexable",
                    document_id=document_id,
                    document_name=document_name,
                    file_category=resolved_category,
                )
                if await DocumentProcessingStatus.mark_indexing_completed(document_id, 0, task_id=task_id) is None:
                    return superseded
                await publish_rag_document_status_updated(task_id, di.authz_service)
                return {
                    "document_id": document_id,
                    "document_name": document_name,
                    "namespace": namespace_id,
                    "status": "skipped",
                    "reason": "non_indexable_file_category",
                }

            rag_provider = (
                get_rag_provider(
                    provider, settings=settings, billing_service=di.billing_service
                )
                if provider is not None
                else di.rag_provider
            )
            meta = ensure_ttl_seconds_in_metadata(
                dict(metadata),
                default_ttl_seconds=settings.rag.ttl.default_ttl_seconds,
            )

            try:
                source = await FileGate(di.authz_service).open(
                    document_id, SessionPrincipal(user_id=str(trace_user_id).strip(), company_id=company_id),
                )
                if source.record.company_id != company_id or source.record.checksum != meta.get("source_checksum"):
                    raise ValueError("File version changed before indexing")
                document = await rag_provider.index_file(
                    namespace_id=namespace_id,
                    source=source,
                    document_name=document_name,
                    metadata=meta,
                    upload_profile=binding,
                )
            except Exception as e:
                if not await DocumentProcessingStatus.mark_indexing_failed(document_id, str(e), task_id=task_id):
                    return superseded
                await publish_rag_document_status_updated(task_id, di.authz_service)
                raise

            raw_chunks = document.metadata.get("total_chunks")
            if not isinstance(raw_chunks, int) or isinstance(raw_chunks, bool):
                raise ValueError("RAG document metadata.total_chunks must be an integer")
            chunks = raw_chunks
            runtime = document.metadata.get("indexing_runtime")
            completed = await DocumentProcessingStatus.mark_indexing_completed(
                document_id,
                chunks,
                task_id=task_id,
                indexing_runtime=(
                    require_json_object(runtime, "RAG document metadata.indexing_runtime")
                    if runtime is not None
                    else None
                ),
            )
            if completed is None:
                return superseded
            await publish_rag_document_status_updated(task_id, di.authz_service)

            logger.info("rag.worker.document_id", document_name=document_name, document_id=document.document_id)

            return {
                "document_id": document.document_id,
                "document_name": document_name,
                "namespace": namespace_id,
                "status": "completed",
            }
    finally:
        clear_context()
