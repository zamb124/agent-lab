"""Crawl enrichment E2E: real HTTP fetch + MockLLM + RAG ingest."""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from core.models.context_models import Context
from tests.fixtures.crawl_indexes import CrawlIndex
from tests.search.integration.crawl_strict_e2e_support import (
    CrawlLLM,
    CrawlStrictE2ESite,
    index_enriched_site,
    poll_crawl_job_metric,
    poll_enriched_urls,
    poll_index_search_hits,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.real_taskiq,
    pytest.mark.timeout(600, func_only=True),
]


@pytest.mark.asyncio
async def test_crawl_enrichment_indexes_document_with_page_summary(
    search_client: AsyncClient,
    rag_worker: None,
    search_worker: None,
    inference_service: None,
    search_system_context: Context,
    crawl_site: CrawlStrictE2ESite,
    crawl_llm: CrawlLLM,
) -> None:
    _ = rag_worker, search_worker, inference_service, search_system_context
    await crawl_llm.prepare()
    search_index_id, crawl_profile_id, _, job_id = await index_enriched_site(
        search_client, CrawlIndex.SUMMARY.slug, crawl_site,
    )
    enriched = await poll_enriched_urls(
        search_client,
        crawl_profile_id=crawl_profile_id,
        min_enriched=1,
        timeout_seconds=300.0,
    )

    await crawl_llm.verify(enriched, crawl_site)
    _ = await poll_crawl_job_metric(
        search_client, crawl_profile_id=crawl_profile_id, crawl_job_id=job_id,
        metric="urls_enriched", min_value=1, timeout_seconds=30.0,
    )

    hit = await poll_index_search_hits(
        search_client,
        search_index_id=search_index_id,
        query="documentation examples",
        url_domain=crawl_site.domain,
        content_marker=crawl_llm.output.page_title,
        timeout_seconds=120.0,
    )
    assert hit["search_index_id"] == search_index_id
