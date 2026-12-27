"""Размещение файла в дереве: цепочка каталогов и строка FileRecord в одной транзакции."""

from __future__ import annotations

from dataclasses import dataclass

from oxyde import atomic

from core.authz.models import AuthzObject, AuthzSubject, AuthzTuple
from core.authz.service import AuthzService
from core.authz.types import AuthzRelation
from core.context import resolve_namespace_or_raise
from core.documents.authz.tuples import (
    document_catalog_company_link,
    document_catalog_company_viewer_tuple,
    document_catalog_lister_tuple,
    document_catalog_owner_tuple,
    document_catalog_parent_tuple,
    document_catalog_source_tuple,
    document_file_catalog_link,
    document_file_owner_tuple,
    document_file_source_tuple,
)
from core.documents.catalog import DocumentCatalog
from core.documents.names import split_catalog_path, validate_original_name
from core.documents.paths import SourceAnchor, placed_path, source_anchor, source_object_key
from core.documents.placement import DocumentEnsureResult, DocumentPlacement
from core.errors.boundary import (
    PlatformAccessDeniedError,
    PlatformConflictError,
    PlatformNotFoundError,
)
from core.files.create_spec import FileSourceKind, FileSourceRef
from core.files.models import FileRecord
from core.files.registry import is_docs_placement_exempt
from core.utils.time import utcnow


@dataclass(frozen=True, slots=True)
class PlaceResult:
    record: FileRecord
    created_catalogs: list[DocumentCatalog]
    source: AuthzObject | None


class DocumentTreeService:
    def __init__(self, authz: AuthzService) -> None:
        self._authz: AuthzService = authz

    async def place(
        self,
        record: FileRecord,
        *,
        source_kind: FileSourceKind,
        source_ref: FileSourceRef,
        placement: DocumentPlacement | None,
        namespace: str | None = None,
        user_id: str,
    ) -> PlaceResult:
        if record.source_kind == FileSourceKind.DOCUMENT_REVISION and source_kind != FileSourceKind.DOCUMENT_REVISION:
            raise PlatformAccessDeniedError("A revision cannot be moved out of document history")
        # Служебные файлы вне дерева принадлежат компании и не требуют рабочего пространства.
        if source_kind is not FileSourceKind.OFFICE_DOCUMENT and is_docs_placement_exempt(source_kind):
            stored = record.model_copy(update={"source_kind": source_kind.value, "catalog_id": None})
            _ = await FileRecord.set(stored)
            return PlaceResult(record=stored, created_catalogs=[], source=None)
        namespace = resolve_namespace_or_raise(namespace)
        if source_kind is FileSourceKind.OFFICE_DOCUMENT:
            return await self._place_office(
                record, placement=placement, namespace=namespace, user_id=user_id,
            )
        company_id = record.company_id
        if company_id is None or company_id == "":
            raise ValueError("company_id is required")
        path = placed_path(source_kind, source_ref)
        anchor = source_anchor(source_kind, source_ref, company_id=company_id)
        return await self._place_at(
            record,
            company_id=company_id,
            namespace=namespace,
            user_id=user_id,
            source_kind=source_kind,
            segments=path,
            anchor=anchor,
            managed=True,
            conflict="autorename",
            dedupe_identical=source_ref.delivery_id is None,
            start_catalog_id=None,
        )

    async def ensure_path(
        self,
        *,
        company_id: str,
        namespace: str,
        user_id: str,
        parent_catalog_id: str | None,
        catalog_path: list[str],
        company_visible: bool,
    ) -> DocumentCatalog:
        return await self._ensure_catalog(
            company_id=company_id, namespace=namespace, user_id=user_id,
            parent_catalog_id=parent_catalog_id, segments=split_catalog_path(catalog_path),
            anchor=SourceAnchor(0, None, company_visible and parent_catalog_id is None), managed=False,
        )

    async def ensure_source_path(
        self, *, company_id: str, namespace: str, user_id: str,
        source_kind: FileSourceKind, source_ref: FileSourceRef,
    ) -> DocumentEnsureResult:
        """Resolve path and access from a typed source before the first upload."""
        anchor = source_anchor(source_kind, source_ref, company_id=company_id)
        await self._require_source_edit(anchor, user_id)
        segments = placed_path(source_kind, source_ref)
        catalog = await self._ensure_catalog(
            company_id=company_id, namespace=namespace, user_id=user_id,
            parent_catalog_id=None, segments=segments,
            anchor=anchor, managed=True,
        )
        return DocumentEnsureResult(catalog_id=catalog.catalog_id, catalog_path=segments)

    async def _ensure_catalog(
        self, *, company_id: str, namespace: str, user_id: str, parent_catalog_id: str | None,
        segments: list[str], anchor: SourceAnchor, managed: bool,
    ) -> DocumentCatalog:
        async with atomic(using="shared"):
            catalog, created = await DocumentCatalog.ensure_chain(
                company_id=company_id, namespace=namespace, user_id=user_id, segments=segments,
                start_catalog_id=parent_catalog_id, managed=managed, anchor_index=anchor.index,
                anchor_source_object=source_object_key(anchor.source) if anchor.source else None,
                anchor_company_visible=anchor.company_visible,
            )
        await self._sync_created(created, source=anchor.source)
        return catalog

    async def _place_office(
        self,
        record: FileRecord,
        *,
        placement: DocumentPlacement | None,
        namespace: str,
        user_id: str,
    ) -> PlaceResult:
        if placement is None:
            raise ValueError("office document requires placement")
        company_id = record.company_id
        if company_id is None or company_id == "":
            raise ValueError("company_id is required")
        segments = split_catalog_path(placement.catalog_path)
        return await self._place_at(
            record,
            company_id=company_id,
            namespace=namespace,
            user_id=user_id,
            source_kind=FileSourceKind.OFFICE_DOCUMENT,
            segments=segments,
            anchor=None,
            managed=False,
            conflict=placement.conflict,
            start_catalog_id=placement.catalog_id,
        )

    async def _place_at(
        self,
        record: FileRecord,
        *,
        company_id: str,
        namespace: str,
        user_id: str,
        source_kind: FileSourceKind,
        segments: list[str],
        anchor: SourceAnchor | None,
        managed: bool,
        conflict: str,
        dedupe_identical: bool = False,
        start_catalog_id: str | None,
    ) -> PlaceResult:
        original_name = validate_original_name(record.original_name)
        source = anchor.source if anchor is not None else None
        anchor_source_object = None
        if anchor is not None and anchor.source is not None:
            anchor_source_object = source_object_key(anchor.source)
        chosen, created = await DocumentCatalog.place_record(
            record.model_copy(update={"original_name": original_name}),
            company_id=company_id,
            namespace=namespace,
            user_id=user_id,
            segments=segments,
            managed=managed,
            conflict=conflict,
            dedupe_identical=dedupe_identical,
            start_catalog_id=start_catalog_id,
            source_kind=source_kind,
            anchor_index=None if anchor is None else anchor.index,
            anchor_source_object=anchor_source_object,
            anchor_company_visible=False if anchor is None else anchor.company_visible,
        )
        await self._sync_created(created, source=source)
        await self._sync_file(chosen, user_id=user_id, source=source)
        return PlaceResult(record=chosen, created_catalogs=created, source=source)

    async def _sync_created(self, created: list[DocumentCatalog], *, source: AuthzObject | None) -> None:
        now = utcnow()
        try:
            for catalog in created:
                writes = self._catalog_tuples(catalog, source=source)
                await self._authz.write(writes)
                await DocumentCatalog.mark_authz_synced(catalog.catalog_id, now)
        except Exception:
            for catalog in reversed(created):
                _ = await DocumentCatalog.delete_in_namespace(
                    catalog.catalog_id,
                    catalog.company_id,
                    catalog.namespace,
                )
            raise

    def _catalog_tuples(self, catalog: DocumentCatalog, *, source: AuthzObject | None) -> list[AuthzTuple]:
        writes = [
            document_catalog_owner_tuple(catalog.catalog_id, catalog.owner_user_id),
            document_catalog_company_link(catalog.catalog_id, catalog.company_id),
        ]
        if catalog.parent_catalog_id is None:
            if catalog.company_visible or catalog.managed:
                writes.append(
                    document_catalog_lister_tuple(catalog.catalog_id, catalog.company_id)
                )
        else:
            writes.append(document_catalog_parent_tuple(catalog.catalog_id, catalog.parent_catalog_id))
        if catalog.company_visible:
            writes.append(document_catalog_company_viewer_tuple(catalog.catalog_id, catalog.company_id))
        if catalog.source_object is not None and source is not None and source.fga_id == catalog.source_object:
            writes.append(document_catalog_source_tuple(catalog.catalog_id, source))
        return writes

    async def _sync_file(self, record: FileRecord, *, user_id: str, source: AuthzObject | None) -> None:
        if record.catalog_id is None:
            return
        owner = record.uploaded_by if record.uploaded_by else user_id
        writes = [
            document_file_owner_tuple(record.file_id, owner),
            document_file_catalog_link(record.file_id, record.catalog_id),
        ]
        if source is not None:
            writes.append(document_file_source_tuple(record.file_id, source))
        await self._authz.write(writes)
        now = utcnow()
        await FileRecord.mark_authz_synced(record.file_id, now)

    async def require_catalog_edit(self, catalog_id: str, user_id: str) -> None:
        await self._authz.require_can_edit(AuthzObject.document_catalog(catalog_id), user_id=user_id)

    async def user_can_edit_source(self, source: AuthzObject, user_id: str) -> bool:
        return await self._authz.can_edit(source, user_id=user_id)

    async def authorize_placement(
        self,
        *,
        user_id: str,
        company_id: str,
        namespace: str,
        source_kind: FileSourceKind,
        source_ref: FileSourceRef,
        placement: DocumentPlacement | None,
    ) -> None:
        _ = namespace
        if is_docs_placement_exempt(source_kind) and source_kind is not FileSourceKind.OFFICE_DOCUMENT:
            return
        if source_kind is FileSourceKind.OFFICE_DOCUMENT:
            if placement is None or placement.catalog_id is None:
                return
            await self.require_catalog_edit(placement.catalog_id, user_id)
            return
        anchor = source_anchor(source_kind, source_ref, company_id=company_id)
        await self._require_source_edit(anchor, user_id)

    async def _require_source_edit(self, anchor: SourceAnchor, user_id: str) -> None:
        if anchor.source is None:
            return
        allowed = await self._authz.can_edit(anchor.source, user_id=user_id)
        if not allowed:
            raise PlatformAccessDeniedError("no access to place a file for this source")

    async def move_file(
        self,
        record: FileRecord,
        *,
        catalog_id: str,
        original_name: str | None,
        conflict: str,
        namespace: str,
    ) -> FileRecord:
        if record.company_id is None:
            raise PlatformNotFoundError("file has no company")
        if record.catalog_id is None:
            raise PlatformConflictError("file is not in the document tree")
        previous_catalog_id = record.catalog_id
        moved = await DocumentCatalog.assign_file(
            record,
            company_id=record.company_id,
            namespace=namespace,
            catalog_id=catalog_id,
            original_name=original_name or record.original_name,
            conflict=conflict,
            dedupe_identical=False,
        )
        if previous_catalog_id != catalog_id:
            await self._authz.write_and_delete(
                [document_file_catalog_link(record.file_id, catalog_id)],
                [document_file_catalog_link(record.file_id, previous_catalog_id)],
            )
        return moved

    async def sync_pending_authz(self, *, limit: int) -> int:
        catalogs = await DocumentCatalog.list_pending_authz_by_created_at_asc(limit=limit)
        synced = 0
        for catalog in catalogs:
            source = None
            if catalog.source_object is not None:
                source = AuthzObject.from_fga_id(catalog.source_object)
            await self._authz.write(self._catalog_tuples(catalog, source=source))
            await DocumentCatalog.mark_authz_synced(catalog.catalog_id, utcnow())
            synced += 1
        files = await FileRecord.list_pending_authz_with_catalog_by_created_at_asc(limit=limit)
        for record in files:
            if record.catalog_id is None or record.uploaded_by is None:
                continue
            await self._sync_file(record, user_id=record.uploaded_by, source=None)
            synced += 1
        return synced

    async def can_list_catalog(self, catalog_id: str, user_id: str) -> bool:
        return await self._authz.check(
            AuthzSubject.user(user_id),
            AuthzRelation.CAN_LIST,
            AuthzObject.document_catalog(catalog_id),
        )
