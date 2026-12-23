"""Second crawl fetch with enrichment enabled should skip unchanged URL."""

from __future__ import annotations

import pytest

from apps.search.models import CrawlUrl
from tests.fixtures.crawl_indexes import CrawlIndex
from tests.search.integration.crawl_strict_e2e_support import (
    index_example_domain,
    poll_crawl_job_metric,
    poll_enriched_urls,
    queue_domain,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.timeout(600, func_only=True),
]

REAL_CRAWL_DOMAIN = "example.com"


@pytest.mark.usefixtures("live_crawl_llm")
@pytest.mark.asyncio
async def test_crawl_enrichment_second_fetch_skips_unchanged_url(
    search_client,
    search_worker,
    inference_service,
    rag_worker,
    search_system_context,
):
    _, crawl_profile_id, domain_id, _ = await index_example_domain(
        search_client, CrawlIndex.RECHECK.slug, enrich=True,
    )
    url_page = await CrawlUrl.page_for_profile_by_updated_at_desc(
        crawl_profile_id=crawl_profile_id,
        crawl_status="indexed",
        domain=REAL_CRAWL_DOMAIN,
        content_type=None,
        primary_topic=None,
        enriched_only=None,
        limit=1,
        offset=0,
    )
    assert url_page.total >= 1
    crawl_url_id = url_page.items[0].crawl_url_id

    await poll_enriched_urls(
        search_client,
        crawl_profile_id=crawl_profile_id,
        min_enriched=1,
        timeout_seconds=120.0,
    )

    await CrawlUrl.requeue_indexed_for_content_recheck(crawl_url_id)

    second_id = await queue_domain(search_client, crawl_profile_id, domain_id)
    second = await poll_crawl_job_metric(
        search_client, crawl_profile_id=crawl_profile_id, crawl_job_id=second_id,
        metric="urls_skipped", min_value=1, timeout_seconds=90.0,
    )
    assert second["urls_enriched"] == 0
    assert second["urls_indexed"] == 0
