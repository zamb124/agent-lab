"""Second crawl fetch with enrichment enabled should skip unchanged URL."""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from apps.search.models import CrawlUrl
from core.models.context_models import Context
from tests.fixtures.crawl_indexes import CrawlIndex
from tests.search.integration.crawl_strict_e2e_support import (
    CrawlLLM,
    CrawlStrictE2ESite,
    index_enriched_site,
    poll_crawl_job_metric,
    poll_enriched_urls,
    queue_domain,
)

pytestmark = [
    pytest.mark.integration,
    pytest.mark.real_taskiq,
    pytest.mark.timeout(600, func_only=True),
]


@pytest.mark.asyncio
async def test_crawl_enrichment_second_fetch_skips_unchanged_url(
    search_client: AsyncClient,
    search_worker: None,
    inference_service: None,
    rag_worker: None,
    search_system_context: Context,
    crawl_site: CrawlStrictE2ESite,
    crawl_llm: CrawlLLM,
) -> None:
    _ = rag_worker, search_worker, inference_service, search_system_context
    await crawl_llm.prepare()
    _, crawl_profile_id, domain_id, _ = await index_enriched_site(
        search_client, CrawlIndex.RECHECK.slug, crawl_site,
    )
    enriched = await poll_enriched_urls(
        search_client,
        crawl_profile_id=crawl_profile_id,
        min_enriched=1,
        timeout_seconds=120.0,
    )

    await crawl_llm.verify(enriched, crawl_site)
    await CrawlUrl.requeue_indexed_for_content_recheck(enriched[0].crawl_url_id)

    second_id = await queue_domain(search_client, crawl_profile_id, domain_id)
    second = await poll_crawl_job_metric(
        search_client, crawl_profile_id=crawl_profile_id, crawl_job_id=second_id,
        metric="urls_skipped", min_value=1, timeout_seconds=90.0,
    )
    assert second["urls_enriched"] == 0
    assert second["urls_indexed"] == 0
    assert crawl_site.requests == ["/", "/"]
    assert len(await crawl_llm.capture()) == 1
