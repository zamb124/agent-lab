"""Bind retrieval to authorized file versions and return reusable page references."""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from core.authz.models import AuthzObject
from core.authz.service import AuthzService
from core.context import require_active_company, require_context
from core.errors.boundary import PlatformAccessDeniedError
from core.files.create_spec import FileSourceKind
from core.files.models import FileRecord
from core.files.object_store.policy import visible_stored_files
from core.files.selection import FileSelection
from core.rag.models import (
    DocumentProcessingStatus,
    RAGDocument,
    RAGDocumentContent,
    RAGFileSelections,
    RAGMetadata,
    RAGMetadataFilter,
    RAGSearchResult,
)
from core.scopes import combine_rag_filters
from core.types import JsonValue


async def resolve_selections(refs: RAGFileSelections | None, authz: AuthzService) -> list[FileSelection]:
    if refs is None:
        return []
    if not refs or any(ref.path or ref.ocr_id for ref in refs):
        raise ValueError("Select indexed files or page ranges. Nested entries and OCR snapshots are not indexed separately.")
    files = await visible_stored_files(await FileRecord.get_many(sorted({ref.file_id for ref in refs})), authz)
    unique: dict[tuple[str, int, int], FileSelection] = {}
    for ref in refs:
        file = files.get(ref.file_id)
        if file is None:
            raise PlatformAccessDeniedError("Selected file is unavailable")
        if not file.checksum or (ref.checksum is not None and ref.checksum != file.checksum):
            raise ValueError("Selected file version is unavailable")
        unique[(ref.file_id, ref.page_start, ref.page_end)] = ref.model_copy(update={"checksum": file.checksum})
    return list(unique.values())


def selection_filter(refs: list[FileSelection]) -> RAGMetadataFilter:
    """Each ID stays paired with its checksum and both bounds before top-k."""
    conditions: list[RAGMetadataFilter] = []
    for ref in refs:
        if not ref.checksum or ref.path:
            raise ValueError("Expected a resolved file version")
        condition: RAGMetadataFilter = {"document_id": ref.file_id, "source_checksum": ref.checksum}
        if ref.page_start:
            condition["page_index"] = {"$gte": ref.page_start}
        if ref.page_end >= 0:
            condition = combine_rag_filters(condition, {"page_index": {"$lte": ref.page_end}})
        conditions.append(condition)
    if not conditions:
        raise ValueError("Missing file selection")
    identity: RAGMetadataFilter = {"external_file_owner": "peer"}
    return combine_rag_filters(
        identity, conditions[0] if len(conditions) == 1 else {"$or": list[JsonValue](conditions)}
    )


def owned_by_namespace(record: FileRecord, namespace: str) -> bool:
    ref = record.metadata.get("source_ref")
    return (
        record.source_kind == FileSourceKind.RAG_DOCUMENT
        and isinstance(ref, dict)
        and ref.get("namespace_id") == namespace
    )


async def _current_versions(file_ids: Iterable[str], authz: AuthzService) -> dict[str, str]:
    ids = sorted(set(file_ids))
    if not ids:
        return {}
    visible = await visible_stored_files(await FileRecord.get_many(ids), authz)
    return {key: record.checksum for key, record in visible.items() if record.checksum}


def _metadata(item: RAGDocument | RAGDocumentContent | RAGSearchResult) -> RAGMetadata:
    return item.attributes if isinstance(item, RAGSearchResult) else item.metadata


def _source_id(item: RAGDocument | RAGDocumentContent | RAGSearchResult) -> str:
    # Agentset lists remote document IDs for deletion, separately from the file ID.
    source = _metadata(item).get("document_id") if isinstance(item, RAGDocument) else None
    return source if isinstance(source, str) else item.document_id


async def authorized_results[T: (RAGDocument, RAGDocumentContent, RAGSearchResult)](
    items: Sequence[T], authz: AuthzService,
) -> list[T]:
    """Apply the same source ACL and version check to lists, full text and search."""
    versions = await _current_versions(
        (_source_id(item) for item in items if _metadata(item).get("external_file_owner") == "peer"), authz
    )
    return [
        item for item in items
        if _metadata(item).get("external_file_owner") != "peer"
        or (_source_id(item) in versions and _metadata(item).get("source_checksum") == versions[_source_id(item)])
    ]


async def visible_statuses(
    rows: Sequence[DocumentProcessingStatus], authz: AuthzService,
) -> dict[str, DocumentProcessingStatus]:
    versions = await _current_versions((row.document_id for row in rows), authz)
    scoped = [
        row for row in rows if row.document_id in versions
        and (row.extra_metadata or {}).get("source_checksum") == versions[row.document_id]
    ]
    if not scoped:
        return {}
    company = require_active_company().company_id
    targets = {row.namespace_id: AuthzObject.platform_namespace(company, row.namespace_id) for row in scoped}
    allowed = await authz.viewable_objects(list(targets.values()), user_id=require_context().user.user_id)
    return {row.document_id: row for row in scoped if targets[row.namespace_id] in allowed}


async def authorize_hits(
    hits: list[RAGSearchResult], refs: list[FileSelection], authz: AuthzService
) -> list[RAGSearchResult]:
    """Recheck after retrieval, before sending any text to the reranker."""
    selected: dict[str, list[FileSelection]] = {}
    for ref in refs:
        selected.setdefault(ref.file_id, []).append(ref)
    results: list[RAGSearchResult] = []
    for hit in await authorized_results(hits, authz):
        if hit.attributes.get("external_file_owner") != "peer":
            if not refs:
                results.append(hit)
            continue
        checksum = hit.attributes.get("source_checksum")
        if not isinstance(checksum, str) or (refs and hit.document_id not in selected):
            continue
        page = hit.page_index
        if refs and not any(
            ref.checksum == checksum
            and (
                (ref.page_start == 0 and ref.page_end == -1)
                or (page is not None and ref.page_start <= page and (ref.page_end == -1 or page <= ref.page_end))
            )
            for ref in selected[hit.document_id]
        ):
            continue
        source = FileSelection(
            file_id=hit.document_id, checksum=checksum,
            page_start=page if page is not None else 0, page_end=page if page is not None else -1,
        )
        results.append(hit.model_copy(update={"ref": source}))
    return results
