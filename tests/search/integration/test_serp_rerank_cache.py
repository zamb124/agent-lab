"""Повторная оценка страниц использует тот же Redis и скоринг, что и RAG."""

import pytest

from core.config import get_settings
from core.rag.models import RAGSearchResult
from core.rag.post_retrieval_rerank import apply_rerank_after_retrieve_by_score_desc, rerank_options
from core.search import (
    MetaSearchRefineRequest,
    MetaSearchRequest,
    MetaSearchRetrievalOverrides,
    WebSearchResult,
)


@pytest.mark.asyncio
async def test_refine_reuses_passage_scores_and_invalidates_edited_text(
    search_di, search_system_context, provider_litserve_service, enable_serp_rerank, unique_id,
) -> None:
    _ = search_system_context, provider_litserve_service, enable_serp_rerank
    service = search_di.meta_search_service
    query = f"история Казани {unique_id}"
    settings = get_settings()
    resolution = rerank_options(None, None, settings)
    model = resolution.model or resolution.billing_resource_id or settings.rag.reranker.billing_model_id
    cache = service._rerank_score_cache
    stable = "Казань\nКремль"
    edited = "Казань\nИстория Казанского кремля"

    def passage_keys(question: str, endpoint: str):
        return cache.passage_keys(
            model=model, provider=resolution.provider, url=endpoint, query=question, passages=[stable, edited],
        )

    assert resolution.url
    keys = passage_keys(query, resolution.url)
    await cache.set_scores(keys, {stable: 0.314159})

    async def refine(passages: list[str]):
        pool = [
            WebSearchResult(
                title="Казань", snippet=text.split("\n")[1], url=f"https://example.org/{rank}",
                display_url="example.org", provider="index", provider_rank=rank, rank=rank,
            )
            for rank, text in enumerate(passages, 1)
        ]
        key = await service._serp_cache_service.store_pool(
            query=query, mode="quick", index_ids=["runet"], ranked=pool,
        )
        return await service.refine(MetaSearchRefineRequest(serp_cache_key=key, query=query))

    first = await refine([stable, edited, stable])
    assert [item.rank for item in first.results] == [1, 2, 3]
    assert [item.score for item in first.results if item.snippet == "Кремль"] == [0.314159, 0.314159]
    saved = await cache.get_scores(keys)
    assert set(saved) == {stable, edited}
    assert await cache.get_scores(passage_keys(query + " летом", resolution.url)) == {}
    assert await cache.get_scores(passage_keys(query, resolution.url + "/other")) == {}
    # Ровно те же тексты в RAG, но один идентификатор чанка в двух пространствах.
    chunks = [
        RAGSearchResult(
            namespace=namespace, chunk_id="1", content=text, document_name="guide", document_id="doc", score=0.0,
        )
        for namespace, text in [("first", stable), ("second", edited)]
    ]
    ranked = await apply_rerank_after_retrieve_by_score_desc(
        results=chunks, query=query, provider_name="pgvector", request_rerank=True, profile_sd=None,
        settings=settings, score_cache=cache,
    )
    assert {item.content: item.score for item in ranked} == saved
    again = await refine([edited, stable])
    assert {item.snippet: item.score for item in again.results} == {
        "Кремль": 0.314159,
        "История Казанского кремля": round(saved[edited], 6),
    }


@pytest.mark.asyncio
async def test_short_deep_preview_has_pool_for_deferred_rerank(
    search_di, search_system_context, provider_litserve_service, enable_serp_rerank, unique_id,
) -> None:
    _ = search_system_context, provider_litserve_service, enable_serp_rerank
    service = search_di.meta_search_service
    query = f"выходные {unique_id}"
    request = MetaSearchRequest(
        query=query, mode="deep", retrieval_overrides=MetaSearchRetrievalOverrides(rerank=False),
    )
    result = WebSearchResult(title="Казань", url="https://example.org/", provider="index", provider_rank=1)
    preview = await service._finalize_paged_response(request, [result], {}, ["runet"])
    assert preview.serp_cache_key and not preview.has_more
    refined = await service.refine(MetaSearchRefineRequest(
        serp_cache_key=preview.serp_cache_key, query=query, mode="deep",
    ))
    assert refined.rank_stage == "refined"
    assert [item.url for item in refined.results] == [result.url]
