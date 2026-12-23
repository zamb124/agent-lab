"""Real HTTP crawl integration: sitemap discovery, fetch, RAG ingest, index search."""

from datetime import UTC, datetime

import pytest

from apps.search.config import get_search_settings
from apps.search.models import (
    CrawlDomain,
    CrawlDomainSeed,
    CrawlProfile,
    CrawlProfileCreateRequest,
    CrawlUrl,
)
from core.search.index_models import SearchIndexCreateRequest
from tests.search.conftest import make_search_index_slug
from tests.search.integration.crawl_strict_e2e_support import (
    index_example_domain,
    poll_index_search_hits,
)

pytestmark = [pytest.mark.timeout(180, func_only=True), pytest.mark.network]

REAL_CRAWL_DOMAIN = "example.com"
REAL_CRAWL_QUERY = "documentation examples"


@pytest.mark.asyncio
async def test_discover_sitemap_example_com_real_http(crawl_search_di, search_system_context, unique_id):
    search_di = crawl_search_di
    from apps.search.crawl.url_filter import build_url_filter
    from apps.search.services.crawl.sitemap_parser import discover_sitemap_urls

    search_index_id = make_search_index_slug(unique_id)
    crawl_profile_id = f"cr_{search_index_id}"[:64]

    await search_di.search_index_service.create(
        SearchIndexCreateRequest(
            search_index_id=search_index_id,
            display_name=f"Crawl discover {unique_id}",
            rag_namespace_id=f"{search_index_id}:ns",
            rag_collection_id=search_index_id,
        )
    )
    await search_di.crawl_service.create_profile(
        CrawlProfileCreateRequest(
            crawl_profile_id=crawl_profile_id,
            search_index_id=search_index_id,
            seed_source="manual",
            max_urls_per_domain_per_tick=2,
            browser_fallback_enabled=False,
        )
    )
    await CrawlDomain.upsert_seed_batch(
        crawl_profile_id,
        [CrawlDomainSeed(domain=REAL_CRAWL_DOMAIN, category="docs", domain_rank=1)],
        next_crawl_after=datetime.now(UTC),
    )
    due = await CrawlDomain.list_due_by_next_crawl_after_asc(
        crawl_profile_id,
        now=datetime.now(UTC),
        limit=1,
    )
    assert due
    domain_row = due[0]

    profile_bundle = await CrawlProfile.require_with_index(crawl_profile_id)
    entries = await discover_sitemap_urls(
        domain_row.domain,
        timeout_seconds=get_search_settings().crawl.http_timeout_seconds,
        max_urls=get_search_settings().crawl.sitemap_max_urls_per_domain,
        max_sitemap_bytes=get_search_settings().crawl.sitemap_max_bytes,
        url_filter=build_url_filter(profile_bundle.profile, domain_row),
    )
    assert entries
    assert any(entry.url.startswith("https://") for entry in entries)

    stats = await CrawlUrl.upsert_from_sitemap(
        domain_row.crawl_domain_id,
        entries,
    )
    assert stats.inserted + stats.updated >= 1


@pytest.mark.asyncio
async def test_crawl_fetch_indexes_example_com_and_search_finds_content(
    search_client,
    rag_worker,
    inference_service,
    search_worker,
    search_system_context,
    unique_id,
):
    search_index_id, _, _, _ = await index_example_domain(search_client, make_search_index_slug(unique_id), enrich=False)
    hit = await poll_index_search_hits(
        search_client,
        search_index_id=search_index_id,
        query=REAL_CRAWL_QUERY,
        url_domain=REAL_CRAWL_DOMAIN,
        content_marker=REAL_CRAWL_QUERY,
        timeout_seconds=90.0,
    )
    assert hit["search_index_id"] == search_index_id
    assert hit["source_type"] == "platform_index"
