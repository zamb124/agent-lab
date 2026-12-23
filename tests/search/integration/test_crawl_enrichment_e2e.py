"""Crawl enrichment E2E: real HTTP fetch + Linnex LLM + RAG ingest."""

from __future__ import annotations

import pytest

from tests.fixtures.crawl_indexes import CrawlIndex
from tests.search.integration.crawl_strict_e2e_support import (
    index_example_domain,
    poll_crawl_job_metric,
    poll_enriched_urls,
    poll_index_search_hits,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.timeout(600, func_only=True),
]

REAL_CRAWL_DOMAIN = "example.com"
REAL_CRAWL_QUERY = "documentation examples"


@pytest.mark.usefixtures("live_crawl_llm")
@pytest.mark.asyncio
async def test_crawl_enrichment_indexes_example_com_with_page_summary(
    search_client,
    rag_worker,
    search_worker,
    inference_service,
    search_system_context,
):
    search_index_id, crawl_profile_id, _, job_id = await index_example_domain(
        search_client, CrawlIndex.SUMMARY.slug, enrich=True,
    )
    await poll_enriched_urls(
        search_client,
        crawl_profile_id=crawl_profile_id,
        min_enriched=1,
        timeout_seconds=300.0,
    )

    await poll_crawl_job_metric(
        search_client, crawl_profile_id=crawl_profile_id, crawl_job_id=job_id,
        metric="urls_enriched", min_value=1, timeout_seconds=30.0,
    )

    hit = await poll_index_search_hits(
        search_client,
        search_index_id=search_index_id,
        query=REAL_CRAWL_QUERY,
        url_domain=REAL_CRAWL_DOMAIN,
        content_marker="Example",
        timeout_seconds=120.0,
    )
    assert hit["search_index_id"] == search_index_id
