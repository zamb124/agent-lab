"""Real HTTP fetch, TaskIQ and RAG indexing with scoped MockLLM backfill."""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from apps.search.di import SearchDi
from core.models.context_models import Context
from tests.fixtures.crawl_indexes import CrawlIndex
from tests.search.integration.crawl_strict_e2e_support import (
    CrawlLLM,
    CrawlStrictE2ESite,
    assert_layer1_urls_without_enrichment,
    create_search_index_and_profile,
    enable_llm_enrichment_layer,
    index_strict_sites,
    poll_enriched_urls,
    poll_index_search_hits,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.real_taskiq,
    pytest.mark.timeout(900, func_only=True),
]


@pytest.mark.asyncio
async def test_crawl_multi_site_layer1_parse_and_index_search_strict(
    search_client: AsyncClient,
    crawl_sites: tuple[CrawlStrictE2ESite, ...],
    search_worker: None,
    rag_worker: None,
    rag_service: None,
    inference_service: None,
    search_system_context: Context,
    unique_id: str,
) -> None:
    """Слой 1: real HTTP fetch + RAG ingest + index search по списку сайтов."""
    _ = (
        search_worker,
        rag_worker,
        rag_service,
        inference_service,
        search_system_context,
    )
    search_index_id, crawl_profile_id = await create_search_index_and_profile(
        search_client,
        search_index_id=f"idx_crawl_raw_{unique_id}",
        llm_enrichment_enabled=False,
    )
    indexed_urls = await index_strict_sites(
        search_client, crawl_sites,
        crawl_profile_id=crawl_profile_id,
        timeout_seconds=360.0,
    )
    assert_layer1_urls_without_enrichment(indexed_urls, crawl_sites)

    for site in crawl_sites:
        hit = await poll_index_search_hits(
            search_client,
            search_index_id=search_index_id,
            query=site.search_query,
            url_domain=site.domain,
            content_marker=site.content_marker,
            timeout_seconds=180.0,
        )
        assert hit["search_index_id"] == search_index_id
        assert hit["source_type"] == "platform_index"
        assert site.domain in hit["url"]


@pytest.mark.asyncio
async def test_crawl_multi_site_two_layer_parse_search_then_llm_strict(
    search_client: AsyncClient,
    crawl_sites: tuple[CrawlStrictE2ESite, ...],
    search_worker: None,
    rag_worker: None,
    rag_service: None,
    inference_service: None,
    search_di: SearchDi,
    crawl_llm: CrawlLLM,
    search_system_context: Context,
) -> None:
    """
    Полный двухслойный прогон:
    1) parse + index + search (без LLM)
    2) requeue → LLM enrichment → повторный index search с enriched metadata
    """
    _ = (
        search_worker,
        rag_worker,
        rag_service,
        inference_service,
        search_system_context,
    )

    search_index_id, crawl_profile_id = await create_search_index_and_profile(
        search_client,
        search_index_id=CrawlIndex.BACKFILL.slug,
        llm_enrichment_enabled=False,
    )
    layer1_urls = await index_strict_sites(
        search_client, crawl_sites,
        crawl_profile_id=crawl_profile_id,
        timeout_seconds=360.0,
    )
    assert_layer1_urls_without_enrichment(layer1_urls, crawl_sites)

    for site in crawl_sites:
        hit = await poll_index_search_hits(
            search_client,
            search_index_id=search_index_id,
            query=site.search_query,
            url_domain=site.domain,
            content_marker=site.content_marker,
            timeout_seconds=120.0,
        )
        assert site.domain in hit["url"]

    assert await crawl_llm.capture() == []
    await crawl_llm.prepare(len(crawl_sites))
    requeued = await enable_llm_enrichment_layer(search_di, crawl_profile_id)
    assert requeued == len(crawl_sites)

    enriched_urls = await poll_enriched_urls(
        search_client,
        crawl_profile_id=crawl_profile_id,
        min_enriched=len(crawl_sites),
        required_domains=frozenset(site.domain for site in crawl_sites),
        timeout_seconds=600.0,
    )
    await crawl_llm.verify(enriched_urls, *crawl_sites)

    for site in crawl_sites:
        hit = await poll_index_search_hits(
            search_client,
            search_index_id=search_index_id,
            query=crawl_llm.output.page_title,
            url_domain=site.domain,
            content_marker=crawl_llm.output.page_title,
            timeout_seconds=120.0,
        )
        assert site.domain in hit["url"]
