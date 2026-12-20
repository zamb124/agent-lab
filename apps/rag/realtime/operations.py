"""Бизнес-функции RAG: один `op_*` на verb для REST и WS RPC."""

from __future__ import annotations

from uuid import uuid4

from pydantic import Field

import core.tracing.attributes as trace_attributes
from apps.rag.config import get_rag_settings
from apps.rag.di import Di
from apps.rag.file_scope import (
    authorize_hits,
    authorized_results,
    owned_by_namespace,
    resolve_selections,
    selection_filter,
    visible_statuses,
)
from apps.rag.models import (
    DocumentStatusesBatchResponse,
    GlobalSearchResponse,
    IndexFileRequest,
    IndexFileResponse,
    IngestTextRequest,
    NamespaceCreateRequest,
    NamespaceDeleteResponse,
    ProviderInfo,
    ProvidersView,
    RagDocumentDeleteResult,
    SearchResponse,
)
from apps.rag.namespace_access import (
    require_registered_rag_namespace,
    validate_ingest_text_body,
    validate_rag_user_metadata,
)
from apps.rag.tasks.task_names import RAG_INDEX_FILE
from core.ai.platform_config import require_ai_platform
from core.ai.rerank_client import AIRerankerClientError
from core.authz.models import AuthzObject
from core.billing.service import BillingService
from core.clients.rag_models import RagDocumentIdArgs, RagDocumentIdsArgs, RagNamespaceDocumentArgs
from core.context import get_context, require_active_company, require_context
from core.errors.boundary import PlatformAccessDeniedError, PlatformNotFoundError
from core.files.models import FileRecord
from core.files.object_store.policy import visible_stored_files
from core.files.selection import FileSelection
from core.logging import get_logger
from core.models import StrictBaseModel
from core.models.identity_models import Namespace, User
from core.pagination import OffsetPage
from core.rag.base_provider import BaseRAGProvider, validate_metadata_filters
from core.rag.factory import get_rag_provider
from core.rag.models import (
    DocumentProcessingStatus,
    RAGDocument,
    RAGDocumentContent,
    RAGGlobalSearchRequest,
    RAGIngestTextResponse,
    RAGMetadata,
    RAGMetadataFilter,
    RAGNamespaceSearchRequest,
    RAGSearchOptions,
)
from core.rag.post_retrieval_rerank import (
    apply_rerank_after_retrieve_by_score_desc,
    apply_rerank_after_retrieve_grouped_by_score_desc,
)
from core.rag.rag_http_namespace_search import filter_search_request_options
from core.rag.search_options_resolver import resolve_platform_search_options
from core.rag.ttl import ensure_ttl_seconds_in_metadata
from core.scopes import combine_rag_filters, rag_visibility_filter, scope_context_for_execution
from core.tasks import enqueue
from core.tracing.operation_span import traced_operation
from core.utils.time import format_instant
from core.websocket import (
    EmptyPayload,
    WsCommandError,
    raise_forbidden,
    raise_invalid,
    raise_not_found,
)

logger = get_logger(__name__)


class RagNamespaceCreatePayload(NamespaceCreateRequest):
    provider: str | None = None


class RagNamespaceDeletePayload(StrictBaseModel):
    name: str = Field(min_length=1)
    provider: str | None = None


DOCUMENT_BATCH_SIZE = 100


class RagDocumentsListPayload(StrictBaseModel):
    namespace_id: str = Field(min_length=1)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=DOCUMENT_BATCH_SIZE, ge=1, le=1000)
    provider: str | None = None


class RagIngestTextPayload(IngestTextRequest):
    namespace_id: str = Field(min_length=1)
    provider: str | None = None


class RagIndexFilePayload(IndexFileRequest):
    namespace_id: str = Field(min_length=1)
    provider: str | None = None


class RagNamespaceSearchPayload(RAGNamespaceSearchRequest):
    namespace_id: str = Field(min_length=1)
    provider: str | None = None


class RagGlobalSearchPayload(RAGGlobalSearchRequest):
    provider: str | None = None





def _resolve_provider(
    provider: str | None, *, billing_service: BillingService
) -> tuple[BaseRAGProvider, str]:
    settings = get_rag_settings()
    rag_provider = (
        get_rag_provider(provider, settings=settings, billing_service=billing_service)
        if provider
        else get_rag_provider(settings=settings, billing_service=billing_service)
    )
    provider_name = provider if provider is not None else settings.rag.default_provider
    return rag_provider, provider_name


async def _company_view(di: Di) -> str:
    company_id = require_active_company().company_id
    await di.authz_service.require_can_view(AuthzObject.company(company_id))
    return company_id


async def _company_admin(di: Di) -> str:
    company_id = require_active_company().company_id
    await di.authz_service.require_company_admin(company_id=company_id)
    return company_id


async def _namespace(di: Di, namespace_id: str) -> None:
    try:
        await require_registered_rag_namespace(
            namespace_id,
            authz_service=di.authz_service,
            namespace_service=di.namespace_service,
        )
    except PlatformAccessDeniedError as exc:
        raise_forbidden(exc)
    except PlatformNotFoundError as exc:
        raise_not_found(exc, str(exc))


async def op_namespaces_create(
    payload: RagNamespaceCreatePayload,
    *,
    user: User,
    di: Di,
) -> Namespace:
    _ = user
    company_id = await _company_admin(di)
    rag_provider, _provider_name = _resolve_provider(payload.provider, billing_service=di.billing_service)
    try:
        _ = await rag_provider.create_namespace(
            name=payload.name, description=payload.description
        )
        namespace = await di.namespace_service.get_or_create(
            payload.name, description=payload.description
        )
    except ValueError as exc:
        raise_invalid(exc)
    logger.info("rag.namespace", name=payload.name, company_id=company_id)
    return namespace


async def op_namespaces_remove(
    payload: RagNamespaceDeletePayload,
    *,
    user: User,
    di: Di,
) -> NamespaceDeleteResponse:
    _ = user
    company_id = await _company_admin(di)
    rag_provider, _provider_name = _resolve_provider(payload.provider, billing_service=di.billing_service)
    provider_deleted = await rag_provider.delete_namespace(payload.name)
    ns_from_repo = await di.namespace_service.get(payload.name)
    if not provider_deleted and ns_from_repo is None:
        raise WsCommandError("not_found", "Namespace not found", error_code='not_found')
    _ = await di.namespace_service.delete(payload.name)
    logger.info("rag.namespace", name=payload.name, company_id=company_id)
    return NamespaceDeleteResponse(success=True, name=payload.name)


async def op_documents_list(
    payload: RagDocumentsListPayload,
    *,
    user: User,
    di: Di,
) -> OffsetPage[RAGDocument]:
    _ = user
    await _namespace(di, payload.namespace_id)
    rag_provider, _provider_name = _resolve_provider(payload.provider, billing_service=di.billing_service)
    items: list[RAGDocument] = []
    total = 0
    active_ids: set[str] = set()
    batch_size = DOCUMENT_BATCH_SIZE
    offset = 0
    while True:
        statuses = await DocumentProcessingStatus.list_for_namespace_by_updated_at_desc(
            payload.namespace_id, status=["pending", "processing", "failed"], limit=batch_size, offset=offset,
        )
        for status in (await visible_statuses(statuses, di.authz_service)).values():
            if status.document_id in active_ids:
                continue
            active_ids.add(status.document_id)
            total += 1
            if not payload.offset < total <= payload.offset + payload.limit:
                continue
            items.append(
                RAGDocument(
                    document_id=status.document_id,
                    name=status.document_name,
                    namespace=status.namespace_id,
                    status=status.status,
                    created_at=format_instant(status.created_at),
                    metadata={
                        "file_size": status.file_size,
                        "error_message": status.error_message,
                        "task_id": status.task_id,
                        "created_at": format_instant(status.created_at),
                        "updated_at": format_instant(status.updated_at),
                    },
                )
            )
        if len(statuses) < batch_size:
            break
        offset += batch_size
    async for batch in rag_provider.document_pages(payload.namespace_id, batch_size=batch_size):
        for doc in await authorized_results(batch, di.authz_service):
            if doc.document_id in active_ids:
                continue
            if payload.offset <= total < payload.offset + payload.limit:
                items.append(doc)
            total += 1
    return OffsetPage[RAGDocument](items=items, total=total, limit=payload.limit, offset=payload.offset)


async def op_documents_ingest_text(
    payload: RagIngestTextPayload,
    *,
    user: User,
    di: Di,
) -> RAGIngestTextResponse:
    _ = user
    await _namespace(di, payload.namespace_id)
    try:
        validate_rag_user_metadata(payload.metadata)
        text = validate_ingest_text_body(payload.text)
    except ValueError as exc:
        raise_invalid(exc)
    context = require_context()
    company_id = require_active_company().company_id
    if {"external_file_owner", "index_task_id"}.intersection(payload.metadata):
        raise_invalid(ValueError("File ownership is assigned by index-file"))
    merged_meta: RAGMetadata = dict(payload.metadata)
    merged_meta["company_id"] = company_id
    merged_meta["uploaded_by_user_id"] = context.user.user_id
    if payload.document_id:
        merged_meta["document_id"] = payload.document_id
    settings = get_rag_settings()
    try:
        merged_meta = ensure_ttl_seconds_in_metadata(
            merged_meta, default_ttl_seconds=settings.rag.ttl.default_ttl_seconds
        )
    except ValueError as exc:
        raise_invalid(exc)
    rag_provider, provider_name = _resolve_provider(payload.provider, billing_service=di.billing_service)
    doc = await rag_provider.upload_document_from_text(
        namespace_id=payload.namespace_id,
        text=text,
        document_name=payload.document_name,
        metadata=merged_meta,
    )
    return RAGIngestTextResponse(
        document_id=doc.document_id,
        document_name=doc.name,
        namespace_id=payload.namespace_id,
        status=doc.status,
        provider=provider_name,
    )


async def _enqueue_indexing_task(
    *,
    namespace_id: str,
    document_id: str,
    document_name: str,
    file_size: int,
    metadata_dict: RAGMetadata,
    provider: str | None,
) -> tuple[str, str]:
    settings = get_rag_settings()
    try:
        metadata_dict = ensure_ttl_seconds_in_metadata(
            metadata_dict, default_ttl_seconds=settings.rag.ttl.default_ttl_seconds
        )
    except ValueError as exc:
        raise_invalid(exc)
    ttl_raw = metadata_dict["ttl_seconds"]
    if not isinstance(ttl_raw, int) or isinstance(ttl_raw, bool):
        raise RuntimeError("ensure_ttl_seconds_in_metadata returned non-integer ttl_seconds")
    task_id = uuid4().hex
    metadata_dict["index_task_id"] = task_id
    _ = await DocumentProcessingStatus.upsert_pending(
        document_id=document_id,
        task_id=task_id,
        namespace_id=namespace_id,
        document_name=document_name,
        file_size=file_size,
        ttl_seconds=ttl_raw,
        extra_metadata={"source_checksum": metadata_dict["source_checksum"]},
    )
    company_id = require_active_company().company_id
    try:
        task = await enqueue(
            RAG_INDEX_FILE,
            taskiq_task_id=task_id,
            company_id=company_id,
            workspace_namespace=require_context().active_namespace,
            namespace_id=namespace_id,
            document_name=document_name,
            metadata=dict(metadata_dict),
            provider=provider,
        )
    except Exception:
        _ = await DocumentProcessingStatus.mark_indexing_failed(
            document_id, "Indexing could not be queued", task_id=task_id,
        )
        raise
    return document_id, task.task_id


async def op_documents_index_file(
    payload: RagIndexFilePayload,
    *,
    user: User,
    di: Di,
) -> IndexFileResponse:
    _ = user
    await _namespace(di, payload.namespace_id)
    try:
        validate_rag_user_metadata(payload.metadata)
    except ValueError as exc:
        raise_invalid(exc)
    file_id = payload.file_id.strip()
    if file_id == "":
        raise WsCommandError("ws_invalid_payload", "file_id is required", error_code='ws_invalid_payload')
    context = require_context()
    company_id = require_active_company().company_id
    file_record = await FileRecord.get(file_id)
    if file_record is None:
        raise WsCommandError("not_found", "File not found", error_code='not_found')
    if file_record.company_id != company_id:
        raise WsCommandError("forbidden", "File does not belong to the company", error_code='forbidden')
    if not await visible_stored_files({file_id: file_record}, di.authz_service):
        raise PlatformAccessDeniedError("File is unavailable")
    if payload.document_name is None or payload.document_name == "":
        document_name = file_record.original_name
    else:
        document_name = payload.document_name
    metadata_dict: RAGMetadata = dict(payload.metadata)
    metadata_dict["document_id"] = file_id
    metadata_dict["file_id"] = file_id
    metadata_dict["source_checksum"] = file_record.checksum
    metadata_dict["company_id"] = company_id
    metadata_dict["uploaded_by_user_id"] = context.user.user_id
    metadata_dict["external_file_owner"] = "peer"
    document_id, task_id = await _enqueue_indexing_task(
        namespace_id=payload.namespace_id,
        document_id=file_id,
        document_name=document_name,
        file_size=file_record.file_size,
        metadata_dict=metadata_dict,
        provider=payload.provider,
    )
    return IndexFileResponse(
        document_id=document_id,
        task_id=task_id,
        status="pending",
        file_id=file_id,
    )


async def _remove_document(
    payload: RagNamespaceDocumentArgs, di: Di, *, remove_source: bool,
) -> RagDocumentDeleteResult:
    await _namespace(di, payload.namespace_id)
    company = require_active_company().company_id
    await di.authz_service.require_can_edit(AuthzObject.platform_namespace(company, payload.namespace_id))
    async with DocumentProcessingStatus.index_transaction(payload.namespace_id, payload.document_id):
        source = await FileRecord.get(payload.document_id) if remove_source else None
        if source is not None and (
            source.company_id != company or not owned_by_namespace(source, payload.namespace_id)
        ):
            raise WsCommandError("forbidden", "Only the index can be removed for an external file", error_code="forbidden")
        provider, _ = _resolve_provider(payload.provider, billing_service=di.billing_service)
        removed = await DocumentProcessingStatus.remove_for_namespace(payload.namespace_id, payload.document_id)
        success = await provider.delete_document(payload.namespace_id, payload.document_id)
        if not success and not removed and source is None:
            raise WsCommandError("not_found", "Document not found", error_code="not_found")
        if source is not None:
            _ = await di.files_service.delete(source.file_id)
    return RagDocumentDeleteResult(success=True, document_id=payload.document_id)


async def op_documents_remove(
    payload: RagNamespaceDocumentArgs, *, user: User, di: Di,
) -> RagDocumentDeleteResult:
    _ = user
    return await _remove_document(payload, di, remove_source=True)


async def op_documents_index_remove(
    payload: RagNamespaceDocumentArgs, *, user: User, di: Di,
) -> RagDocumentDeleteResult:
    _ = user
    return await _remove_document(payload, di, remove_source=False)


async def op_documents_content(
    payload: RagNamespaceDocumentArgs,
    *,
    user: User,
    di: Di,
) -> RAGDocumentContent:
    _ = user
    await _namespace(di, payload.namespace_id)
    rag_provider, _provider_name = _resolve_provider(payload.provider, billing_service=di.billing_service)
    try:
        content = await rag_provider.get_document_content(payload.namespace_id, payload.document_id)
    except ValueError as exc:
        raise WsCommandError("internal", str(exc), error_code='internal') from exc
    if content is None or not await authorized_results([content], di.authz_service):
        raise WsCommandError("not_found", "Document content not found", error_code='not_found')
    return content


async def op_documents_status(
    payload: RagDocumentIdArgs,
    *,
    user: User,
    di: Di,
) -> DocumentProcessingStatus:
    response = await op_documents_statuses(
        RagDocumentIdsArgs(namespace_id=payload.namespace_id, document_ids=[payload.document_id]), user=user, di=di,
    )
    status = response.statuses.get(payload.document_id)
    if status is None:
        raise WsCommandError("not_found", "Document status not found", error_code='not_found')
    return status


async def op_documents_statuses(
    payload: RagDocumentIdsArgs,
    *,
    user: User,
    di: Di,
) -> DocumentStatusesBatchResponse:
    _ = user
    _ = await _company_view(di)
    normalized_ids: list[str] = []
    seen: set[str] = set()
    for raw_id in payload.document_ids:
        document_id = raw_id.strip()
        if document_id == "":
            raise WsCommandError("ws_invalid_payload", "document_ids must not contain empty values", error_code='ws_invalid_payload')
        if document_id in seen:
            continue
        seen.add(document_id)
        normalized_ids.append(document_id)
    if not normalized_ids:
        raise WsCommandError("ws_invalid_payload", "document_ids is required", error_code='ws_invalid_payload')
    rows = await DocumentProcessingStatus.found_by_namespace_and_document_ids(payload.namespace_id, normalized_ids)
    found = await visible_statuses(list(rows.values()), di.authz_service)
    statuses: dict[str, DocumentProcessingStatus | None] = {
        document_id: found.get(document_id) for document_id in normalized_ids
    }
    return DocumentStatusesBatchResponse(statuses=statuses)


async def op_search_defaults(
    payload: EmptyPayload,
    *,
    user: User,
    di: Di,
) -> RAGSearchOptions:
    _ = payload, user
    company_id = require_active_company().company_id
    await di.authz_service.require_can_view(AuthzObject.company(company_id))
    return resolve_platform_search_options(
        document_indexing=require_ai_platform().rag.document_indexing
    )


def _scope_visible_filters(filters: RAGMetadataFilter | None) -> RAGMetadataFilter | None:
    """Retrieval-граница скоупов: visibility-фильтр поверх клиентского.

    Исполнение с пользовательским контекстом не читает chunk'и чужих user/session
    фактов — фильтр сужает выдачу pgvector до видимых по ``scope_visible`` ещё в SQL,
    а не после гидрации. Внутренний pipeline (контекст без пользователя) фильтра
    не получает по контракту ``scope_context_for_execution``.
    """
    scope_ctx = scope_context_for_execution(get_context())
    if scope_ctx is None:
        return filters
    return combine_rag_filters(filters, rag_visibility_filter(scope_ctx))


async def _search_scope(
    payload: RAGNamespaceSearchRequest, di: Di
) -> tuple[list[FileSelection], RAGMetadataFilter | None]:
    try:
        if payload.filters is not None:
            validate_metadata_filters(payload.filters)
        refs = await resolve_selections(payload.refs, di.authz_service)
        filters = _scope_visible_filters(payload.filters)
        if refs:
            filters = combine_rag_filters(filters, selection_filter(refs))
        return refs, filters
    except ValueError as exc:
        raise_invalid(exc)


async def op_search_namespace(
    payload: RagNamespaceSearchPayload,
    *,
    user: User,
    di: Di,
) -> SearchResponse:
    _ = user
    await _namespace(di, payload.namespace_id)
    refs, filters = await _search_scope(payload, di)
    rag_provider, provider_name = _resolve_provider(payload.provider, billing_service=di.billing_service)
    settings = get_rag_settings()
    resolved_search_options = resolve_platform_search_options(
        document_indexing=require_ai_platform().rag.document_indexing,
        overrides=filter_search_request_options(payload),
        per_channel_top_k=payload.per_channel_top_k,
    )
    try:
        async with traced_operation(
            "rag.search.namespace",
            event_type="rag.search",
            operation_category="rag_search",
            resource_type="rag.namespace",
            resource_id=payload.namespace_id,
            extra_attributes={
                trace_attributes.ATTR_RAG_STAGE: "search",
                "platform.rag.search_pool_size": payload.limit,
            },
        ) as span:
            results = await rag_provider.search(
                namespace_id=payload.namespace_id,
                query=payload.query,
                limit=payload.limit,
                filters=filters,
                search_options=resolved_search_options,
            )
            results = await authorize_hits(results, refs, di.authz_service)
            results = await apply_rerank_after_retrieve_by_score_desc(
                results=results,
                query=payload.query,
                provider_name=provider_name,
                request_rerank=resolved_search_options.rerank,
                profile_sd=None,
                settings=settings,
                request_rerank_max_candidates=resolved_search_options.rerank_max_candidates,
                score_cache=di.rerank_score_cache,
            )
            if resolved_search_options.rerank:
                results = await authorized_results(results, di.authz_service)
            span.set_attribute("platform.rag.result_count", len(results))
    except AIRerankerClientError as exc:
        raise WsCommandError("internal", str(exc.detail), error_code='internal') from exc
    return SearchResponse(
        results=results,
        query=payload.query,
        namespace_id=payload.namespace_id,
        provider=provider_name,
    )


async def op_search_global(
    payload: RagGlobalSearchPayload,
    *,
    user: User,
    di: Di,
) -> GlobalSearchResponse:
    _ = user
    if not payload.namespace_ids:
        raise WsCommandError("ws_invalid_payload", "No namespaces provided", error_code='ws_invalid_payload')
    for namespace_id in payload.namespace_ids:
        await _namespace(di, namespace_id)
    refs, filters = await _search_scope(payload, di)
    rag_provider, provider_name = _resolve_provider(payload.provider, billing_service=di.billing_service)
    settings = get_rag_settings()
    resolved_search_options = resolve_platform_search_options(
        document_indexing=require_ai_platform().rag.document_indexing,
        overrides=filter_search_request_options(payload),
        per_channel_top_k=payload.per_channel_top_k,
    )
    try:
        results = await rag_provider.search_multiple_namespaces(
            namespace_ids=payload.namespace_ids,
            query=payload.query,
            limit=payload.limit,
            filters=filters,
            search_options=resolved_search_options,
        )
        results = {
            namespace_id: await authorize_hits(hits, refs, di.authz_service)
            for namespace_id, hits in results.items()
        }
        results = await apply_rerank_after_retrieve_grouped_by_score_desc(
            results_by_namespace=results,
            namespace_order=payload.namespace_ids,
            query=payload.query,
            provider_name=provider_name,
            request_rerank=resolved_search_options.rerank,
            profile_sd=None,
            settings=settings,
            request_rerank_max_candidates=resolved_search_options.rerank_max_candidates,
            score_cache=di.rerank_score_cache,
        )
    except AIRerankerClientError as exc:
        raise WsCommandError("internal", str(exc.detail), error_code='internal') from exc
    if resolved_search_options.rerank:
        results = {ns: await authorized_results(hits, di.authz_service) for ns, hits in results.items()}
    return GlobalSearchResponse(results=results, query=payload.query, provider=provider_name)


async def op_providers_list(
    payload: EmptyPayload,
    *,
    user: User,
    di: Di,
) -> ProvidersView:
    _ = payload, user, di
    settings = get_rag_settings()
    if not settings.rag.enabled:
        raise WsCommandError("internal", "RAG is disabled", error_code='internal')
    providers: list[ProviderInfo] = []
    for name, config in settings.rag.providers.items():
        if config.enabled:
            providers.append(
                ProviderInfo(
                    name=name,
                    enabled=True,
                    is_default=(name == settings.rag.default_provider),
                    type=name,
                )
            )
    return ProvidersView(items=providers, current_provider=settings.rag.default_provider)
