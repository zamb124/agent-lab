"""Platform search index provider."""

from __future__ import annotations

import asyncio
import math
import re
import time
import uuid

from apps.search.config import SearchIndexProviderConfig
from apps.search.errors import SearchIndexNotFoundError, SearchIndexSearchDisabledError
from apps.search.services.search_index_service import SearchIndexService
from core.clients.rag_client import RagClient
from core.clients.service_client import ServiceClientError
from core.context import reset_context, set_context
from core.identity.system_bootstrap import build_system_admin_job_context
from core.rag.models import RAGMetadata, RAGSearchResult
from core.rag_indexing_schema import SearchChannelsDefaults
from core.search import (
    PUBLIC_SEARCH_WALL_TIME_SECONDS,
    MetaSearchProviderStatus,
    MetaSearchRequest,
    WebSearchResult,
)
from core.search.index_models import SearchIndexDefinition
from core.search.presentation import (
    build_favicon_proxy_url,
    extract_domain_from_url,
    resolve_preview_image_url,
    resolve_site_name,
)
from core.types import require_json_array

_MIN_USEFUL_CHUNK_CHARS = 40
_MAX_RETRIEVE_LIMIT = 200

# Признаки recency-sensitive запроса: годы, новостная/актуальная лексика (RU+EN).
_RECENCY_QUERY_RE = re.compile(
    r"(?:\b20\d{2}\b|нов(?:ост|ейш|инк)|сегодня|вчера|последн|свеж|актуальн|сейчас"
    + r"|недавн|обновлен|итоги|прогноз|курс|news|latest|today|recent|breaking|update)",
    re.IGNORECASE,
)

# Нормировка Tranco domain_rank: rank 1 -> 1.0, rank 10^6 и хуже -> 0.0.
_DOMAIN_AUTHORITY_LOG_CEILING = 6.0


def is_recency_sensitive_query(query: str) -> bool:
    return _RECENCY_QUERY_RE.search(query) is not None


def _domain_authority(metadata: RAGMetadata) -> float:
    domain_rank = metadata.get("domain_rank")
    if not isinstance(domain_rank, int) or domain_rank < 1:
        return 0.0
    normalized = math.log10(domain_rank) / _DOMAIN_AUTHORITY_LOG_CEILING
    return max(0.0, 1.0 - min(1.0, normalized))


def _apply_domain_authority(
    rag_results: list[RAGSearchResult],
    *,
    weight: float,
) -> list[RAGSearchResult]:
    if weight <= 0.0:
        return rag_results
    boosted: list[RAGSearchResult] = []
    for rag_result in rag_results:
        authority = _domain_authority(rag_result.attributes)
        if authority <= 0.0:
            boosted.append(rag_result)
            continue
        boosted.append(
            rag_result.model_copy(
                update={"score": rag_result.score * (1.0 + weight * authority)}
            )
        )
    return boosted


def _metadata_text_field(metadata: RAGMetadata, field: str) -> str | None:
    raw = metadata.get(field)
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    return text


def _resolve_index_snippet(
    *,
    content: str,
    metadata: RAGMetadata,
    snippet_limit: int,
) -> str:
    page_summary = _metadata_text_field(metadata, "page_summary")
    chunk_text = content.strip()
    llm_enriched = metadata.get("llm_enriched") is True
    if page_summary is not None and llm_enriched:
        return page_summary[:snippet_limit]
    if page_summary is not None and len(chunk_text) < _MIN_USEFUL_CHUNK_CHARS:
        return page_summary[:snippet_limit]
    if page_summary is not None and chunk_text in page_summary:
        return page_summary[:snippet_limit]
    if page_summary is not None:
        combined = f"{page_summary}\n\n{chunk_text}"
        return combined[:snippet_limit]
    return content[:snippet_limit]


def _resolve_index_title(*, document_name: str, metadata: RAGMetadata) -> str:
    page_title = _metadata_text_field(metadata, "page_title")
    if page_title is not None:
        return page_title
    return document_name


def _rag_document_dedup_key(rag_result: RAGSearchResult) -> str:
    canonical_url = _metadata_text_field(rag_result.attributes, "canonical_url")
    if canonical_url is not None:
        return canonical_url
    if rag_result.document_id.strip():
        return f"doc:{rag_result.document_id.strip()}"
    source_url = _metadata_text_field(rag_result.attributes, "source_url")
    if source_url is not None:
        return source_url
    raise ValueError("RAG search result must have canonical_url, document_id, or source_url")


def _dedupe_rag_results_by_score_desc(rag_results: list[RAGSearchResult]) -> list[RAGSearchResult]:
    best_by_key: dict[str, RAGSearchResult] = {}
    for rag_result in rag_results:
        dedup_key = _rag_document_dedup_key(rag_result)
        existing = best_by_key.get(dedup_key)
        if existing is None or rag_result.score > existing.score:
            best_by_key[dedup_key] = rag_result
    deduped = list(best_by_key.values())
    deduped.sort(key=lambda item: (-item.score, item.document_name))
    return deduped


def _merged_by_score_desc(merged: list[WebSearchResult]) -> list[WebSearchResult]:
    """Слияние провайдеров, score DESC, затем provider_rank и title ASC."""
    merged.sort(key=lambda item: (-item.score, item.provider_rank, item.title))
    return merged


class IndexSearchProvider:
    provider_id: str = "index"

    def __init__(
        self,
        config: SearchIndexProviderConfig,
        search_index_service: SearchIndexService,
        rag_client: RagClient,
    ) -> None:
        self._config: SearchIndexProviderConfig = config
        self._search_index_service: SearchIndexService = search_index_service
        self._rag_client: RagClient = rag_client
        self._cache: dict[frozenset[str], tuple[float, list[SearchIndexDefinition]]] = {}

    async def search(
        self,
        request: MetaSearchRequest,
    ) -> tuple[list[WebSearchResult], MetaSearchProviderStatus]:
        index_ids = list(request.index_ids)
        started = time.perf_counter()
        if not self._config.enabled:
            return [], MetaSearchProviderStatus(
                ok=False,
                error="index provider is disabled",
                billing_resource_name="search:index",
            )
        if not index_ids:
            return [], MetaSearchProviderStatus(
                ok=False,
                error="index_ids are required for index provider",
                billing_resource_name="search:index",
            )
        if len(index_ids) > self._config.max_indexes_per_request:
            return [], MetaSearchProviderStatus(
                ok=False,
                error=f"too many index_ids: {len(index_ids)}",
                billing_resource_name="search:index",
            )

        try:
            definitions = await self._load_definitions(index_ids)
        except SearchIndexNotFoundError as exc:
            return [], MetaSearchProviderStatus(
                ok=False,
                error=str(exc),
                billing_resource_name="search:index",
            )
        except SearchIndexSearchDisabledError as exc:
            return [], MetaSearchProviderStatus(
                ok=False,
                error=str(exc),
                billing_resource_name="search:index",
            )

        retrieve_limit = self._resolve_retrieve_limit(request, definitions)
        trace_id = f"search:index:{uuid.uuid4().hex}"
        context_token = set_context(
            await build_system_admin_job_context(
                trace_id=trace_id,
                session_id=f"search:{trace_id}",
                channel="search",
            )
        )
        try:
            try:
                per_index_limit = max(1, math.ceil(retrieve_limit / len(definitions)))
                overrides = request.retrieval_overrides
                rerank_override = overrides.rerank if overrides is not None else None
                per_channel_override = overrides.per_channel_top_k if overrides is not None else None
                tasks = [
                    self._search_single_index(
                        definition,
                        request.query,
                        per_index_limit,
                        rerank_override=rerank_override,
                        per_channel_override=per_channel_override,
                    )
                    for definition in definitions
                ]
                batches = await asyncio.gather(*tasks)
            except (ServiceClientError, ValueError) as exc:
                latency_ms = int((time.perf_counter() - started) * 1000)
                return [], MetaSearchProviderStatus(
                    ok=False,
                    error=str(exc),
                    latency_ms=latency_ms,
                    results_count=0,
                    billing_resource_name="search:index",
                )
            merged: list[WebSearchResult] = []
            for batch in batches:
                merged.extend(batch)
            merged = _merged_by_score_desc(merged)
            ranked: list[WebSearchResult] = []
            for rank, item in enumerate(merged[:retrieve_limit], start=1):
                ranked.append(item.model_copy(update={"rank": rank, "provider_rank": rank}))
            latency_ms = int((time.perf_counter() - started) * 1000)
            if not ranked:
                return [], MetaSearchProviderStatus(
                    ok=False,
                    error="index returned no results",
                    latency_ms=latency_ms,
                    results_count=0,
                    billing_resource_name="search:index",
                )
            return ranked, MetaSearchProviderStatus(
                ok=True,
                latency_ms=latency_ms,
                results_count=len(ranked),
                billing_resource_name="search:index",
            )
        finally:
            reset_context(context_token)

    def _resolve_retrieve_limit(
        self,
        request: MetaSearchRequest,
        definitions: list[SearchIndexDefinition],
    ) -> int:
        if request.retrieve_limit is not None:
            return min(request.retrieve_limit, _MAX_RETRIEVE_LIMIT)
        index_limits = [definition.retrieval.retrieve_limit for definition in definitions]
        default_limit = max(index_limits)
        needed = request.offset + request.limit
        return min(max(default_limit, needed), _MAX_RETRIEVE_LIMIT)

    async def _load_definitions(self, index_ids: list[str]) -> list[SearchIndexDefinition]:
        cache_key = frozenset(index_ids)
        ttl = self._config.registry_cache_ttl_seconds
        if ttl > 0 and cache_key in self._cache:
            cached_at, cached = self._cache[cache_key]
            if time.time() - cached_at <= ttl:
                return cached
        definitions = await self._search_index_service.batch_get_search_enabled(
            index_ids,
            company_id="system",
        )
        if ttl > 0:
            self._cache[cache_key] = (time.time(), definitions)
        return definitions

    async def _search_single_index(
        self,
        definition: SearchIndexDefinition,
        query: str,
        retrieve_limit: int,
        *,
        rerank_override: bool | None = None,
        per_channel_override: int | None = None,
    ) -> list[WebSearchResult]:
        channels = SearchChannelsDefaults(
            semantic=definition.retrieval.semantic,
            lexical=definition.retrieval.lexical,
            lexical_during_rebuild=definition.retrieval.semantic and definition.retrieval.lexical,
        )
        rerank = definition.retrieval.rerank if rerank_override is None else rerank_override
        per_channel_top_k = (
            per_channel_override
            if per_channel_override is not None
            else definition.retrieval.per_channel_top_k
        )
        if per_channel_top_k is None:
            per_channel_top_k = max(retrieve_limit * 3, 150)
        freshness_weight: float | None = None
        freshness_half_life_days: float | None = None
        if definition.retrieval.freshness_weight > 0.0:
            freshness_weight = definition.retrieval.freshness_weight
            freshness_half_life_days = (
                definition.retrieval.freshness_recency_half_life_days
                if is_recency_sensitive_query(query)
                else definition.retrieval.freshness_half_life_days
            )
        raw = await self._rag_client.search(
            definition.rag_namespace_id,
            query,
            limit=retrieve_limit,
            filters={"collection_id": definition.rag_collection_id},
            channels=channels,
            rrf_k=definition.retrieval.rrf_k,
            per_channel_top_k=per_channel_top_k,
            rerank=rerank,
            rerank_max_candidates=definition.retrieval.rerank_max_candidates,
            retrieval=True,
            freshness_weight=freshness_weight,
            freshness_half_life_days=freshness_half_life_days,
            timeout=PUBLIC_SEARCH_WALL_TIME_SECONDS,
        )
        payload = raw
        results_raw = require_json_array(payload.get("results"), "rag search results")
        rag_results: list[RAGSearchResult] = []
        for item in results_raw:
            if isinstance(item, dict):
                rag_results.append(RAGSearchResult.model_validate(item))
        rag_results = _apply_domain_authority(
            rag_results,
            weight=definition.retrieval.domain_authority_weight,
        )
        deduped_rag = _dedupe_rag_results_by_score_desc(rag_results)
        out: list[WebSearchResult] = []
        for index, rag_result in enumerate(deduped_rag, start=1):
            mapped = self._map_result(
                rag_result,
                definition=definition,
                provider_rank=index,
            )
            if mapped is not None:
                out.append(mapped)
        return out

    def _map_result(
        self,
        rag_result: RAGSearchResult,
        *,
        definition: SearchIndexDefinition,
        provider_rank: int,
    ) -> WebSearchResult | None:
        source_url_value = rag_result.attributes.get("source_url")
        if not isinstance(source_url_value, str) or not source_url_value.strip():
            return None
        source_url = source_url_value.strip()
        snippet_limit = definition.retrieval.snippet_max_chars
        headline = _metadata_text_field(rag_result.provenance, "headline")
        snippet = _resolve_index_snippet(
            content=headline if headline is not None else rag_result.content,
            metadata=rag_result.attributes,
            snippet_limit=snippet_limit,
        )
        title = _resolve_index_title(
            document_name=rag_result.document_name,
            metadata=rag_result.attributes,
        )
        heading_trail = [entry.strip() for entry in rag_result.heading_trail if entry.strip()]
        display_url = extract_domain_from_url(source_url)
        site_name = resolve_site_name(metadata=rag_result.attributes, display_url=display_url)
        preview_image_url = resolve_preview_image_url(rag_result.attributes)
        favicon_url = build_favicon_proxy_url(display_url)
        published_at = _metadata_text_field(rag_result.attributes, "date_published")
        return WebSearchResult(
            title=title,
            url=source_url,
            snippet=snippet,
            display_url=display_url,
            provider=self.provider_id,
            provider_rank=provider_rank,
            score=rag_result.score,
            published_at=published_at,
            source_type="platform_index",
            chunk_id=rag_result.chunk_id,
            document_id=rag_result.document_id,
            heading_trail=heading_trail,
            search_index_id=definition.search_index_id,
            site_name=site_name,
            favicon_url=favicon_url,
            preview_image_url=preview_image_url,
        )
