"""Индексация документов Office-каталога в RAG (отдельный namespace на catalog_id)."""

from __future__ import annotations

from typing import Literal

from apps.office.models.api import (
    OfficeCatalogRagIndexEnableResponse,
    OfficeCatalogRagIndexRebuildResponse,
    OfficeCatalogRagIndexSettingsPatchRequest,
    OfficeCatalogRagIndexSettingsResponse,
    OfficeCatalogRagIndexStatusResponse,
    OfficeCatalogRagIndexStatusTotals,
    OfficeCatalogSemanticSearchHit,
    OfficeCatalogSemanticSearchRequest,
    OfficeCatalogSemanticSearchResponse,
)
from apps.office.services.file_binding_metadata import resolve_binding_metadata
from apps.office.services.office_access_service import OfficeAccessService
from core.ai.platform_config import require_ai_platform
from core.clients.rag_client import RagClient
from core.clients.rag_models import RAG_STATUS_BATCH_SIZE
from core.clients.service_client import ServiceClientError
from core.context import get_context
from core.documents.catalog import DocumentCatalog
from core.files.file_ref import stored_file_ref
from core.files.models import FileRecord
from core.files.operations import GrepFilesArgs, MarkdownSearch, read_selection
from core.files.reader.exceptions import FileReadError
from core.files.selection import FileSelection, QuoteRange
from core.logging import get_logger
from core.rag.indexable import effective_rag_file_category, is_rag_indexable_file_category
from core.rag.models import RAGMetadata, RAGSearchOptions, RAGSearchResult
from core.rag.rag_http_namespace_search import (
    filter_search_request_options,
    merge_search_request_options,
)
from core.rag.search_options_resolver import resolve_platform_search_options
from core.types import JsonObject, JsonValue, require_json_object
from core.utils.time import utcnow

logger = get_logger(__name__)

OFFICE_CATALOG_RAG_NAMESPACE_PREFIX = "office-catalog-"


class OfficeCatalogRagIndexService:
    def __init__(
        self,
        rag_client: RagClient,
        office_access_service: OfficeAccessService,
    ) -> None:
        self._access: OfficeAccessService = office_access_service
        self._rag_client: RagClient = rag_client

    @staticmethod
    def rag_namespace_id(catalog_id: str) -> str:
        normalized = catalog_id.strip()
        if normalized == "":
            raise ValueError("catalog_id is required")
        return f"{OFFICE_CATALOG_RAG_NAMESPACE_PREFIX}{normalized}"

    def _require_context(self) -> tuple[str, str, str]:
        context = get_context()
        if context is None:
            raise ValueError("Request context is missing")
        if context.active_company is None:
            raise ValueError("No active company")
        company_id = context.active_company.company_id
        workspace_namespace = context.active_namespace.strip()
        if workspace_namespace == "":
            raise ValueError("active_namespace is required")
        return company_id, workspace_namespace, context.user.user_id

    async def _get_catalog_or_raise(
        self,
        catalog_id: str,
        *,
        company_id: str,
        workspace_namespace: str,
    ) -> DocumentCatalog:
        catalog = await DocumentCatalog.catalog_in_namespace(
            catalog_id,
            company_id,
            workspace_namespace,
        )
        if catalog is None:
            raise ValueError("Catalog not found")
        return catalog

    async def enable(self, catalog_id: str) -> OfficeCatalogRagIndexEnableResponse:
        company_id, workspace_namespace, _user_id = self._require_context()
        catalog = await self._get_catalog_or_raise(
            catalog_id,
            company_id=company_id,
            workspace_namespace=workspace_namespace,
        )
        rag_namespace_id = self.rag_namespace_id(catalog.catalog_id)
        if catalog.rag_index_enabled:
            rebuild = await self.rebuild_catalog(catalog.catalog_id)
            return OfficeCatalogRagIndexEnableResponse(
                rag_namespace_id=rag_namespace_id,
                initial_task_id=rebuild.task_id,
            )
        _ = await self._rag_client.create_namespace(
            rag_namespace_id,
            description=catalog.title,
        )
        catalog.rag_index_enabled = True
        catalog.rag_index_updated_at = utcnow()
        _ = await catalog.save()
        rebuild = await self.rebuild_catalog(catalog.catalog_id)
        return OfficeCatalogRagIndexEnableResponse(
            rag_namespace_id=rag_namespace_id,
            initial_task_id=rebuild.task_id,
        )

    async def disable(self, catalog_id: str) -> None:
        company_id, workspace_namespace, _user_id = self._require_context()
        catalog = await self._get_catalog_or_raise(
            catalog_id,
            company_id=company_id,
            workspace_namespace=workspace_namespace,
        )
        rag_namespace_id = self.rag_namespace_id(catalog.catalog_id)
        try:
            _ = await self._rag_client.delete_namespace(rag_namespace_id)
        except ServiceClientError as exc:
            if not str(exc).startswith("HTTP 404"):
                raise
        catalog.rag_index_enabled = False
        catalog.rag_index_updated_at = utcnow()
        _ = await catalog.save()

    async def index_binding(self, binding: FileRecord) -> JsonObject | None:
        company_id, workspace_namespace, _user_id = self._require_context()
        catalog_id = binding.catalog_id
        if catalog_id is None:
            raise ValueError("file has no catalog")
        catalog = await DocumentCatalog.catalog_in_namespace(
            catalog_id,
            company_id,
            workspace_namespace,
        )
        if catalog is None:
            raise ValueError("Catalog not found")
        if not catalog.rag_index_enabled:
            return None

        file_category = resolve_binding_metadata(
            binding.original_name, binding.content_type.split(";", 1)[0].strip(),
        )[0]
        resolved_category = effective_rag_file_category(
            file_category=file_category, document_name=binding.original_name,
        )
        if not is_rag_indexable_file_category(resolved_category):
            logger.info(
                "office.catalog.rag.index.skip",
                file_id=binding.file_id,
                catalog_id=catalog.catalog_id,
                file_category=resolved_category,
                document_name=binding.original_name,
            )
            return None

        # RAG resolves the file, version and principal from the authenticated request.
        metadata: RAGMetadata = {
            "source": "office",
            "office_namespace": workspace_namespace,
            "catalog_id": catalog_id,
            "document_title": binding.original_name,
            "file_category": file_category,
            "ttl_seconds": 0,
        }
        response = await self._rag_client.index_file(
            self.rag_namespace_id(catalog.catalog_id),
            binding.file_id,
            metadata=metadata,
            document_name=binding.original_name,
        )
        logger.info("office.catalog.rag.index.enqueued", file_id=binding.file_id, catalog_id=catalog.catalog_id)
        return response

    async def unindex_binding(self, catalog_id: str, file_id: str) -> None:
        company_id, workspace_namespace, _user_id = self._require_context()
        catalog = await self._get_catalog_or_raise(
            catalog_id,
            company_id=company_id,
            workspace_namespace=workspace_namespace,
        )
        if not catalog.rag_index_enabled:
            return
        rag_namespace_id = self.rag_namespace_id(catalog.catalog_id)
        try:
            _ = await self._rag_client.delete_document_index(rag_namespace_id, file_id)
        except ServiceClientError as exc:
            if not str(exc).startswith("HTTP 404"):
                raise

    async def _searchable_catalog_ids_in_scope(
        self,
        catalog: DocumentCatalog,
        *,
        company_id: str,
        workspace_namespace: str,
    ) -> list[str]:
        catalog_ids: list[str] = []
        seen: set[str] = set()
        if catalog.rag_index_enabled:
            catalog_ids.append(catalog.catalog_id)
            seen.add(catalog.catalog_id)
        if not catalog.rag_index_include_subcatalogs:
            return catalog_ids
        queue = [catalog.catalog_id]
        while queue:
            current_id = queue.pop(0)
            children = await DocumentCatalog.list_children_by_title_key_asc(
                company_id=company_id,
                namespace=workspace_namespace,
                parent_catalog_id=current_id,
            )
            for child in children:
                if child.catalog_id in seen:
                    continue
                seen.add(child.catalog_id)
                queue.append(child.catalog_id)
                if child.rag_index_enabled:
                    catalog_ids.append(child.catalog_id)
        return catalog_ids

    async def _reindex_catalog_bindings(
        self,
        catalog: DocumentCatalog,
        *,
        company_id: str,
    ) -> tuple[str | None, int]:
        """Ставит каждый документ каталога в очередь RAG через владельца индекса.

        Возвращает task_id последнего поставленного документа и число поставленных.
        """
        bindings = await FileRecord.list_alive_in_catalog_by_updated_at_desc(
            company_id=company_id,
            catalog_id=catalog.catalog_id,
        )
        last_task_id: str | None = None
        enqueued = 0
        for binding in bindings:
            response = await self.index_binding(binding)
            if response is None:
                continue
            task_id = response.get("task_id")
            if not isinstance(task_id, str) or task_id.strip() == "":
                raise ValueError(f"RAG index_file without task_id for file_id={binding.file_id}")
            last_task_id = task_id
            enqueued += 1
        return last_task_id, enqueued

    async def patch_rag_index_settings(
        self,
        catalog_id: str,
        request: OfficeCatalogRagIndexSettingsPatchRequest,
    ) -> OfficeCatalogRagIndexSettingsResponse:
        company_id, workspace_namespace, _user_id = self._require_context()
        call_opts = filter_search_request_options(request)
        update_search_options = request.clear_search_options is True or call_opts is not None
        search_options_json: JsonObject | None = None
        if request.clear_search_options is True:
            search_options_json = None
        elif call_opts is not None:
            search_options_json = call_opts.model_dump(exclude_none=True)
            if search_options_json == {}:
                search_options_json = None
        updated = await self._get_catalog_or_raise(
            catalog_id,
            company_id=company_id,
            workspace_namespace=workspace_namespace,
        )
        if request.include_subcatalogs is not None:
            updated.rag_index_include_subcatalogs = request.include_subcatalogs
        if update_search_options:
            updated.rag_index_search_options = search_options_json
        _ = await updated.save()
        return OfficeCatalogRagIndexSettingsResponse(
            include_subcatalogs=updated.rag_index_include_subcatalogs,
            search_options=self.catalog_search_options_model(updated),
        )

    async def set_include_subcatalogs(
        self,
        catalog_id: str,
        *,
        include_subcatalogs: bool,
    ) -> OfficeCatalogRagIndexSettingsResponse:
        return await self.patch_rag_index_settings(
            catalog_id,
            OfficeCatalogRagIndexSettingsPatchRequest(include_subcatalogs=include_subcatalogs),
        )

    @staticmethod
    def catalog_search_options_model(
        catalog: DocumentCatalog,
    ) -> RAGSearchOptions | None:
        raw = catalog.rag_index_search_options
        if raw is None:
            return None
        return filter_search_request_options(raw)

    async def rebuild_catalog(self, catalog_id: str) -> OfficeCatalogRagIndexRebuildResponse:
        company_id, workspace_namespace, _user_id = self._require_context()
        catalog = await self._get_catalog_or_raise(
            catalog_id,
            company_id=company_id,
            workspace_namespace=workspace_namespace,
        )
        if not catalog.rag_index_enabled:
            raise ValueError("RAG index is not enabled for the catalog")

        searchable_catalog_ids = await self._searchable_catalog_ids_in_scope(
            catalog,
            company_id=company_id,
            workspace_namespace=workspace_namespace,
        )
        if not searchable_catalog_ids:
            raise ValueError("RAG index is not enabled for the catalog")

        last_task_id: str | None = None
        enqueued_total = 0
        for searchable_catalog_id in searchable_catalog_ids:
            searchable_catalog = await self._get_catalog_or_raise(
                searchable_catalog_id,
                company_id=company_id,
                workspace_namespace=workspace_namespace,
            )
            if not searchable_catalog.rag_index_enabled:
                continue
            task_id, enqueued = await self._reindex_catalog_bindings(searchable_catalog, company_id=company_id)
            if task_id is not None:
                last_task_id = task_id
            enqueued_total += enqueued
            searchable_catalog.rag_index_enabled = True
            searchable_catalog.rag_index_updated_at = utcnow()
            _ = await searchable_catalog.save()
        return OfficeCatalogRagIndexRebuildResponse(
            task_id=last_task_id, enqueued_documents=enqueued_total
        )

    async def get_status(self, catalog_id: str) -> OfficeCatalogRagIndexStatusResponse:
        company_id, workspace_namespace, _user_id = self._require_context()
        catalog = await self._get_catalog_or_raise(
            catalog_id,
            company_id=company_id,
            workspace_namespace=workspace_namespace,
        )
        rag_namespace_id = self.rag_namespace_id(catalog.catalog_id)
        searchable_catalog_ids = await self._searchable_catalog_ids_in_scope(
            catalog,
            company_id=company_id,
            workspace_namespace=workspace_namespace,
        )

        indexable: list[FileRecord] = []
        non_indexable_count = 0
        for searchable_catalog_id in searchable_catalog_ids:
            bindings = await FileRecord.list_alive_in_catalog_by_updated_at_desc(
                company_id=company_id,
                catalog_id=searchable_catalog_id,
            )
            for binding in bindings:
                document_name = binding.original_name
                file_category = resolve_binding_metadata(
                    binding.original_name,
                    binding.content_type.split(";", 1)[0].strip(),
                )[0]
                if not is_rag_indexable_file_category(
                    effective_rag_file_category(
                        file_category=file_category,
                        document_name=document_name,
                    )
                ):
                    # Подписи/архивы/unknown не в индексе; старые failed-статусы в UI не считаем.
                    non_indexable_count += 1
                    continue
                indexable.append(binding)

        buckets = await self.batch_status_buckets(indexable)
        totals = OfficeCatalogRagIndexStatusTotals(absent=non_indexable_count)
        for bucket in buckets.values():
            if bucket == "ready":
                totals.ready += 1
            elif bucket == "failed":
                totals.failed += 1
            else:
                # pending / processing / no status row yet (queued after enable)
                totals.pending += 1

        return OfficeCatalogRagIndexStatusResponse(
            enabled=catalog.rag_index_enabled,
            rag_namespace_id=rag_namespace_id,
            include_subcatalogs=catalog.rag_index_include_subcatalogs,
            search_options=self.catalog_search_options_model(catalog),
            platform_defaults=resolve_platform_search_options(
                document_indexing=require_ai_platform().rag.document_indexing
            ),
            totals=totals,
            rag_index_updated_at=catalog.rag_index_updated_at,
        )

    async def batch_status_buckets(
        self,
        records: list[FileRecord],
    ) -> dict[str, Literal["ready", "pending", "failed", "absent"]]:
        """Для каждого каталога запрашиваем только его индекс, включая вложенные каталоги."""
        groups: dict[str, list[str]] = {}
        result: dict[str, Literal["ready", "pending", "failed", "absent"]] = {}
        for record in records:
            if record.file_id in result:
                continue
            result[record.file_id] = "absent"
            if record.catalog_id and record.deleted_at is None:
                groups.setdefault(record.catalog_id, []).append(record.file_id)
        for catalog_id, file_ids in groups.items():
            namespace = self.rag_namespace_id(catalog_id)
            for offset in range(0, len(file_ids), RAG_STATUS_BATCH_SIZE):
                chunk = file_ids[offset : offset + RAG_STATUS_BATCH_SIZE]
                statuses = await self._rag_client.get_documents_processing_statuses(namespace, chunk)
                for file_id in chunk:
                    result[file_id] = self._bucket_from_status_payload(statuses.get(file_id))
        return result

    @staticmethod
    def _bucket_from_status_payload(
        status_payload: JsonObject | None,
    ) -> Literal["ready", "pending", "failed", "absent"]:
        if status_payload is None:
            return "absent"
        status_value = status_payload.get("status")
        if not isinstance(status_value, str):
            raise ValueError("RAG status response.status must be a string")
        if status_value in ("pending", "processing"):
            return "pending"
        if status_value == "failed":
            return "failed"
        if status_value == "completed":
            return "ready"
        raise ValueError(f"Unknown RAG indexing status: {status_value}")

    @staticmethod
    def _catalog_id_from_search_hit(hit: RAGSearchResult) -> str | None:
        metadata_catalog_id = hit.attributes.get("catalog_id")
        if isinstance(metadata_catalog_id, str) and metadata_catalog_id.strip() != "":
            return metadata_catalog_id.strip()
        namespace_id = hit.namespace.strip()
        if namespace_id.startswith(OFFICE_CATALOG_RAG_NAMESPACE_PREFIX):
            catalog_id = namespace_id[len(OFFICE_CATALOG_RAG_NAMESPACE_PREFIX):]
            if catalog_id != "":
                return catalog_id
        return None

    @staticmethod
    def _parse_search_results(raw_results: JsonValue) -> list[RAGSearchResult]:
        if not isinstance(raw_results, list):
            raise ValueError("RAG search response.results must be a list")
        parsed: list[RAGSearchResult] = []
        for item in raw_results:
            if not isinstance(item, dict):
                raise ValueError("RAG search result item must be an object")
            parsed.append(RAGSearchResult.model_validate(item))
        return parsed

    @staticmethod
    def _dedupe_search_hits(hits: list[RAGSearchResult]) -> list[RAGSearchResult]:
        best_by_file_id: dict[str, RAGSearchResult] = {}
        for hit in hits:
            existing = best_by_file_id.get(hit.document_id)
            if existing is None or hit.score > existing.score:
                best_by_file_id[hit.document_id] = hit
        deduped = list(best_by_file_id.values())
        deduped.sort(key=lambda item: item.score, reverse=True)
        return deduped

    @staticmethod
    async def _quote_range(record: FileRecord, hit: RAGSearchResult) -> QuoteRange | None:
        ref = hit.ref
        if (
            ref is None or ref.file_id != record.file_id or not ref.checksum
            or ref.page_start != ref.page_end or ref.ocr_id or ref.path
        ):
            return None
        try:
            page = await read_selection(stored_file_ref(record), ref, embed_images=True)
        except FileReadError:
            return None
        if page.ref.checksum != ref.checksum or not page.text_available:
            return None
        return QuoteRange.locate(page.text, hit.content)

    async def _literal_search(
        self, catalog: DocumentCatalog, query: str, limit: int, *, company_id: str, user_id: str, file_ids: list[str] | None
    ) -> OfficeCatalogSemanticSearchResponse:
        if len(query) > 512:
            raise ValueError("Expected a query up to 512 characters")
        search = MarkdownSearch(
            GrepFilesArgs(
                pattern=query, catalog_id=catalog.catalog_id, limit=limit, ignore_case=True
            )
        )
        async for record in FileRecord.iter_alive(company_id, catalog_id=catalog.catalog_id, file_ids=file_ids):
            if not await self._access.user_can_view_document(
                record, company_id=company_id, user_id=user_id
            ):
                continue
            await search.scan(
                stored_file_ref(record),
                FileSelection(file_id=record.file_id, checksum=record.checksum),
            )
            if search.result.next_offset is not None:
                break
        hits: list[OfficeCatalogSemanticSearchHit] = []
        for match in search.result.matches:
            begin = max(0, match.column - 1 - 100)
            end = match.column - 1 + len(query) + 160
            snippet = (
                ("…" if begin else "")
                + match.text[begin:end]
                + ("…" if end < len(match.text) else "")
            )
            hits.append(
                OfficeCatalogSemanticSearchHit(
                    file_id=match.file_id,
                    catalog_id=catalog.catalog_id,
                    catalog_title=catalog.title,
                    title=match.original_name,
                    snippet=snippet,
                    page=match.page + 1,
                    line=match.line,
                )
            )
        return OfficeCatalogSemanticSearchResponse(
            query=query,
            include_subcatalogs=False,
            catalog_ids=[catalog.catalog_id],
            items=hits,
            searched=search.result.searched,
            complete=search.result.complete and (file_ids is None or len(set(file_ids)) == search.result.searched),
        )

    async def search_catalog(
        self,
        catalog_id: str,
        request: OfficeCatalogSemanticSearchRequest,
    ) -> OfficeCatalogSemanticSearchResponse:
        company_id, workspace_namespace, _user_id = self._require_context()
        catalog = await self._get_catalog_or_raise(
            catalog_id,
            company_id=company_id,
            workspace_namespace=workspace_namespace,
        )
        normalized_query = request.query.strip()
        if normalized_query == "":
            raise ValueError("query is required")
        limit = request.limit
        if request.match_mode == "literal":
            return await self._literal_search(
                catalog, normalized_query, limit, company_id=company_id, user_id=_user_id, file_ids=request.file_ids
            )

        searchable_catalog_ids = await self._searchable_catalog_ids_in_scope(
            catalog,
            company_id=company_id,
            workspace_namespace=workspace_namespace,
        )
        if not searchable_catalog_ids:
            if request.refs is not None:
                raise ValueError("rag_index_disabled: selected content requires an indexed catalog")
            raise ValueError("No indexed catalogs to search")

        selected = request.refs
        if request.file_ids is not None:
            selected = [FileSelection(file_id=fid) for fid in dict.fromkeys(request.file_ids)]
        selected_ids: set[str] | None = None
        complete = True
        if selected is not None:
            ids = {ref.file_id for ref in selected}
            candidates = await FileRecord.get_many(sorted(ids))
            allowed = await self._access.viewable_documents(
                {fid: record for fid, record in candidates.items() if record.catalog_id in searchable_catalog_ids and record.checksum},
                company_id=company_id, user_id=_user_id,
            )
            buckets = await self.batch_status_buckets(list(allowed.values()))
            allowed = {fid: record for fid, record in allowed.items() if buckets[fid] == "ready"}
            selected_ids = set(allowed)
            complete = selected_ids == ids
            if not allowed:
                return OfficeCatalogSemanticSearchResponse(
                    query=normalized_query, include_subcatalogs=catalog.rag_index_include_subcatalogs,
                    catalog_ids=searchable_catalog_ids, items=[], searched=0, complete=False,
                )
            selected = [
                ref if ref.checksum is not None else ref.model_copy(update={"checksum": allowed[ref.file_id].checksum})
                for ref in selected if ref.file_id in allowed
            ]
            selected_catalogs = {record.catalog_id for record in allowed.values()}
            searchable_catalog_ids = [cid for cid in searchable_catalog_ids if cid in selected_catalogs]

        namespace_ids = [self.rag_namespace_id(searchable_id) for searchable_id in searchable_catalog_ids]
        catalog_overrides = self.catalog_search_options_model(catalog)
        request_overrides = filter_search_request_options(request)
        merged_overrides = merge_search_request_options(catalog_overrides, request_overrides)
        resolved_search_options = resolve_platform_search_options(
            document_indexing=require_ai_platform().rag.document_indexing,
            per_channel_top_k=max(limit * 3, limit),
            overrides=merged_overrides,
        )
        if len(namespace_ids) == 1:
            search_payload = require_json_object(
                await self._rag_client.search(
                    namespace_ids[0],
                    normalized_query,
                    limit=limit,
                    refs=selected,
                    filters=request.filters,
                    channels=resolved_search_options.channels,
                    rrf_k=resolved_search_options.rrf_k,
                    per_channel_top_k=resolved_search_options.per_channel_top_k,
                    rerank=resolved_search_options.rerank,
                    rerank_max_candidates=resolved_search_options.rerank_max_candidates,
                    retrieval=resolved_search_options.retrieval,
                    freshness_weight=resolved_search_options.freshness_weight,
                    freshness_half_life_days=resolved_search_options.freshness_half_life_days,
                ),
                "Office catalog RAG search response",
            )
            hits = self._parse_search_results(search_payload["results"])
        else:
            global_payload = require_json_object(
                await self._rag_client.global_search(
                    namespace_ids,
                    normalized_query,
                    limit=limit,
                    refs=selected,
                    filters=request.filters,
                    channels=resolved_search_options.channels,
                    rrf_k=resolved_search_options.rrf_k,
                    per_channel_top_k=resolved_search_options.per_channel_top_k,
                    rerank=resolved_search_options.rerank,
                    rerank_max_candidates=resolved_search_options.rerank_max_candidates,
                    retrieval=resolved_search_options.retrieval,
                    freshness_weight=resolved_search_options.freshness_weight,
                    freshness_half_life_days=resolved_search_options.freshness_half_life_days,
                ),
                "Office catalog RAG global search response",
            )
            raw_results_by_namespace = global_payload["results"]
            if not isinstance(raw_results_by_namespace, dict):
                raise ValueError("RAG global search response.results must be an object")
            hits: list[RAGSearchResult] = []
            for namespace_results in raw_results_by_namespace.values():
                hits.extend(self._parse_search_results(namespace_results))

        if selected_ids is not None:
            hits = [hit for hit in hits if hit.document_id in selected_ids and hit.ref is not None]
        deduped_hits = self._dedupe_search_hits(hits)[:limit]

        # Fetch only returned identities, then recheck current placement and access.
        by_id = await self._access.viewable_documents(
            await FileRecord.get_many([hit.document_id for hit in deduped_hits]),
            company_id=company_id, user_id=_user_id,
        )
        catalog_titles: dict[str, str] = {}
        for searchable_id in searchable_catalog_ids:
            searchable_catalog = await self._get_catalog_or_raise(
                searchable_id,
                company_id=company_id,
                workspace_namespace=workspace_namespace,
            )
            catalog_titles[searchable_catalog.catalog_id] = searchable_catalog.title

        items: list[OfficeCatalogSemanticSearchHit] = []
        for hit in deduped_hits:
            hit_catalog_id = self._catalog_id_from_search_hit(hit)
            if hit_catalog_id is None:
                continue
            binding = by_id.get(hit.document_id)
            if (
                binding is None or binding.catalog_id != hit_catalog_id
                or (hit.ref is not None and hit.ref.checksum != binding.checksum)
            ):
                continue
            catalog_title = catalog_titles.get(hit_catalog_id)
            if catalog_title is None:
                continue
            # Only a follow-up on one explicit source may reopen a page. A normal
            # catalog search never loads file bodies or guesses Markdown offsets.
            span = None
            if request.refs and len(request.refs) == 1 and request.refs[0].checksum:
                span = await self._quote_range(binding, hit)
                live = await self._access.viewable_documents(
                    await FileRecord.get_many([hit.document_id]),
                    company_id=company_id, user_id=_user_id,
                )
                latest = live.get(hit.document_id)
                if latest is None or latest.catalog_id != hit_catalog_id or latest.checksum != binding.checksum:
                    complete = False
                    continue
            items.append(
                OfficeCatalogSemanticSearchHit(
                    file_id=hit.document_id,
                    quote_range=span,
                    catalog_id=hit_catalog_id,
                    catalog_title=catalog_title,
                    title=binding.original_name,
                    snippet=hit.content,
                    score=hit.score,
                    ref=hit.ref,
                    page=hit.page_index + 1 if hit.page_index is not None else None,
                )
            )

        return OfficeCatalogSemanticSearchResponse(
            query=normalized_query,
            include_subcatalogs=catalog.rag_index_include_subcatalogs,
            catalog_ids=searchable_catalog_ids,
            items=items,
            searched=len(selected_ids) if selected_ids is not None else None,
            complete=complete,
        )
