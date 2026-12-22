"""
Пост-retrieval реранк: HTTP-клиент и применение после vector retrieve.

Единая реализация для RAG API, NETWORKLE, worker и любых вызывающих из core/apps.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from dataclasses import dataclass

import core.tracing.attributes as trace_attributes
from core.ai.models import AICostOrigin, ResolvedAIModel
from core.ai.providers import AICapability
from core.ai.rerank_client import AIRerankerClientError
from core.ai.resolver import (
    COST_ORIGIN_COMPANY,
    COST_ORIGIN_PLATFORM,
    CostOrigin,
    resolve_ai_model,
)
from core.ai.runtime import rerank_scores
from core.clients.redis_client import RedisClient
from core.config.base import BaseSettings
from core.rag.models import RAGSearchResult
from core.rag_indexing_schema import IndexProfileSearchDefaults
from core.tracing.operation_span import traced_operation


class RerankScoreCache:
    """
    Redis-кэш rerank-скорингов по ``(endpoint, provider, model, query, passage)``.

    Кросс-энкодер детерминирован для пары (query, passage), поэтому скор
    можно переиспользовать между повторными запросами (пагинация SERP,
    повторные поиски) без нового GPU-вызова.
    """

    def __init__(
        self,
        redis_client: RedisClient,
        *,
        ttl_seconds: int = 1800,
        key_prefix: str = "rag:rerank_score",
    ) -> None:
        if ttl_seconds <= 0:
            raise ValueError("RerankScoreCache: ttl_seconds must be positive")
        self._redis: RedisClient = redis_client
        self._ttl_seconds: int = ttl_seconds
        self._key_prefix: str = key_prefix

    def passage_keys(
        self, *, model: str, provider: str | None, url: str, query: str, passages: list[str],
    ) -> dict[str, str]:
        """Идентичность оценки задают входы модели. Сырые данные не попадают в ключи."""
        scope = json.dumps([provider, url, model, query], ensure_ascii=False)
        prefix = f"{self._key_prefix}:{hashlib.sha256(scope.encode()).hexdigest()}"
        return {text: f"{prefix}:{hashlib.sha256(text.encode()).hexdigest()}" for text in passages}

    async def get_scores(self, keys: dict[str, str]) -> dict[str, float]:
        raw_values = await self._redis.get_batch(list(keys.values()))
        cached: dict[str, float] = {}
        for text, raw_value in zip(keys, raw_values, strict=True):
            if raw_value is None:
                continue
            try:
                score = float(raw_value)
            except ValueError:
                continue
            if math.isfinite(score):
                cached[text] = score
        return cached

    async def set_scores(self, keys: dict[str, str], scores: dict[str, float]) -> None:
        await self._redis.set_batch(
            {keys[text]: repr(score) for text, score in scores.items()},
            ttl=self._ttl_seconds,
        )


@dataclass(frozen=True)
class RerankResolution:
    """Итог резолва rerank: enabled/url/cost_origin/api_key/headers."""

    enabled: bool
    provider: str | None
    model: str | None
    url: str | None
    max_candidates: int | None
    cost_origin: CostOrigin
    billing_resource_id: str | None = None
    api_key: str | None = None
    extra_request_headers: dict[str, str] | None = None


def _ai_cost_origin(resolved: ResolvedAIModel) -> CostOrigin:
    if resolved.cost_origin == "company":
        return COST_ORIGIN_COMPANY
    return COST_ORIGIN_PLATFORM


def _runtime_cost_origin(value: CostOrigin) -> AICostOrigin:
    if value == COST_ORIGIN_COMPANY:
        return "company"
    return "platform"


def _ai_rerank_enabled(resolved: ResolvedAIModel) -> bool:
    raw = resolved.metadata.get("enabled")
    if not isinstance(raw, bool):
        raise ValueError('ResolvedAIModel[rerank].metadata.enabled must be bool')
    return raw


def _ai_rerank_billing_resource_id(resolved: ResolvedAIModel) -> str:
    raw = resolved.metadata.get("billing_resource_id")
    if not isinstance(raw, str) or not raw.strip():
        return resolved.model or "rerank"
    return raw.strip()


def rerank_options(
    request_rerank: bool | None,
    profile_sd: IndexProfileSearchDefaults | None,
    settings: BaseSettings,
) -> RerankResolution:
    effective_sd = profile_sd
    if effective_sd is None:
        effective_sd = settings.rag.document_indexing.search_defaults

    prof = effective_sd.reranker if effective_sd is not None else None
    if request_rerank is not None:
        enabled = request_rerank
    elif prof is not None:
        enabled = prof.enabled
    else:
        enabled = True

    url: str | None = None
    if prof is not None and prof.url and (u := prof.url.strip()):
        url = u

    max_candidates = prof.max_candidates if prof is not None else None

    resolved = resolve_ai_model(
        AICapability.RERANK,
        include_platform_default=True,
    )
    if resolved is None:
        return RerankResolution(
            enabled=False,
            provider=None,
            model=None,
            url=None,
            max_candidates=max_candidates,
            cost_origin=COST_ORIGIN_PLATFORM,
        )
    ai_enabled = _ai_rerank_enabled(resolved)
    effective_enabled = enabled and ai_enabled
    resolved_url = url or resolved.endpoint_url
    return RerankResolution(
        enabled=effective_enabled,
        provider=resolved.provider,
        model=resolved.model,
        url=resolved_url if effective_enabled else None,
        max_candidates=max_candidates,
        cost_origin=_ai_cost_origin(resolved),
        billing_resource_id=_ai_rerank_billing_resource_id(resolved),
        api_key=resolved.api_key,
        extra_request_headers={key: str(value) for key, value in resolved.headers.items()} or None,
    )


async def apply_rerank_after_retrieve_by_score_desc(
    *,
    results: list[RAGSearchResult],
    query: str,
    provider_name: str,
    request_rerank: bool | None,
    profile_sd: IndexProfileSearchDefaults | None,
    settings: BaseSettings,
    request_rerank_max_candidates: int | None = None,
    score_cache: RerankScoreCache | None = None,
) -> list[RAGSearchResult]:
    resolution = rerank_options(request_rerank, profile_sd, settings)
    enabled = resolution.enabled
    url = resolution.url
    max_candidates = request_rerank_max_candidates
    if max_candidates is None:
        max_candidates = resolution.max_candidates
    if not enabled:
        return results
    if provider_name != "pgvector":
        raise AIRerankerClientError(
            status_code=422,
            detail='rerank is supported only for the pgvector provider',
        )
    if not url:
        raise AIRerankerClientError(
            status_code=422,
            detail='rerank is enabled but reranker URL is not set (profile or rag.reranker.base_url)',
        )
    pool = list(results)
    if max_candidates is not None:
        pool = pool[:max_candidates]
    async with traced_operation(
        "rag.rerank.after_retrieve",
        event_type="rag.rerank",
        operation_category="rag_rerank",
        extra_attributes={
            trace_attributes.ATTR_RAG_STAGE: "rerank",
            "platform.rag.rerank_pool_size": len(pool),
        },
    ):
        scores = await score_rerank_passages(
            passages=[item.content for item in pool],
            timeout_seconds=settings.rag.reranker.timeout_seconds,
            cost_origin=_runtime_cost_origin(resolution.cost_origin),
            query=query,
            url=url,
            resolution=resolution,
            settings=settings,
            score_cache=score_cache,
        )
        adjusted: list[tuple[float, float, RAGSearchResult]] = []
        for rerank_score, item in zip(scores, pool):
            freshness_multiplier = item.provenance.get("freshness_multiplier")
            final_score = rerank_score
            if isinstance(freshness_multiplier, (int, float)) and not isinstance(freshness_multiplier, bool):
                final_score = rerank_score * float(freshness_multiplier)
            adjusted.append((final_score, rerank_score, item))
        adjusted.sort(key=lambda entry: entry[0], reverse=True)
        out: list[RAGSearchResult] = []
        for final_score, rerank_score, item in adjusted:
            prov = dict(item.provenance)
            prov["rerank"] = True
            prov["rerank_score"] = rerank_score
            out.append(
                item.model_copy(
                    update={
                        "score": final_score,
                        "provenance": prov,
                    }
                )
            )
        return out


async def score_rerank_passages(
    *,
    passages: list[str],
    query: str,
    url: str,
    resolution: RerankResolution,
    settings: BaseSettings,
    score_cache: RerankScoreCache | None,
    timeout_seconds: float,
    cost_origin: AICostOrigin,
) -> list[float]:
    """Восстанавливает порядок кандидатов после пакетного чтения и оценки промахов."""
    if not passages:
        return []
    unique = list(dict.fromkeys(passages))
    keys: dict[str, str] = {}
    cached: dict[str, float] = {}
    if score_cache is not None:
        keys = score_cache.passage_keys(
            model=resolution.model or resolution.billing_resource_id or settings.rag.reranker.billing_model_id,
            provider=resolution.provider, url=url, query=query, passages=unique,
        )
        cached = await score_cache.get_scores(keys)

    missing = [text for text in unique if text not in cached]
    if not missing:
        return [cached[text] for text in passages]

    scores = await rerank_scores(
        endpoint_url=url,
        query=query,
        passages=missing,
        timeout_seconds=timeout_seconds,
        billing_resource_id=resolution.billing_resource_id or resolution.model or settings.rag.reranker.billing_model_id,
        cost_origin=cost_origin,
        model=resolution.model,
        api_key=resolution.api_key,
        extra_request_headers=resolution.extra_request_headers,
    )
    fresh = dict(zip(missing, scores, strict=True))
    if not all(math.isfinite(score) for score in fresh.values()):
        raise AIRerankerClientError(status_code=502, detail="rerank: non-finite score")
    if score_cache is not None:
        await score_cache.set_scores(keys, fresh)
    cached.update(fresh)
    return [cached[text] for text in passages]


async def apply_rerank_after_retrieve_grouped_by_score_desc(
    *,
    results_by_namespace: dict[str, list[RAGSearchResult]],
    namespace_order: list[str],
    query: str,
    provider_name: str,
    request_rerank: bool | None,
    profile_sd: IndexProfileSearchDefaults | None,
    settings: BaseSettings,
    request_rerank_max_candidates: int | None = None,
    score_cache: RerankScoreCache | None = None,
) -> dict[str, list[RAGSearchResult]]:
    empty = {ns: list(results_by_namespace.get(ns, [])) for ns in namespace_order}
    flat = [r for ns in namespace_order for r in results_by_namespace.get(ns, [])]
    if not flat:
        return empty

    reranked = await apply_rerank_after_retrieve_by_score_desc(
        results=flat,
        query=query,
        provider_name=provider_name,
        request_rerank=request_rerank,
        profile_sd=profile_sd,
        settings=settings,
        request_rerank_max_candidates=request_rerank_max_candidates,
        score_cache=score_cache,
    )
    by_ns: dict[str, list[RAGSearchResult]] = defaultdict(list)
    for item in reranked:
        by_ns[item.namespace].append(item)
    for bucket in by_ns.values():
        bucket.sort(key=lambda r: r.score, reverse=True)
    return {ns: by_ns.get(ns, []) for ns in namespace_order}


__all__ = [
    "apply_rerank_after_retrieve_by_score_desc",
    "apply_rerank_after_retrieve_grouped_by_score_desc",
    "rerank_options",
    "score_rerank_passages",
]
