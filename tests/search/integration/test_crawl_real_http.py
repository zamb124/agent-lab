"""Discover a real HTTP sitemap and index its linked page without public network access."""

from datetime import UTC, datetime

import pytest
from httpx2 import AsyncClient

from apps.search.config import get_search_settings
from apps.search.crawl.url_filter import build_url_filter
from apps.search.models import CrawlDomain, CrawlDomainSeed, CrawlProfile, CrawlUrl
from apps.search.services.crawl.sitemap_parser import discover_sitemap_urls
from tests.search.conftest import make_search_index_slug
from tests.search.integration.crawl_strict_e2e_support import (
    CrawlStrictE2ESite,
    create_search_index_and_profile,
    index_domain,
    poll_index_search_hits,
)

pytestmark = [pytest.mark.integration, pytest.mark.real_taskiq, pytest.mark.usefixtures("search_system_context")]


async def _discover(profile_id: str, site: CrawlStrictE2ESite) -> CrawlDomain:
    now = datetime.now(UTC)
    _ = await CrawlDomain.upsert_seed_batch(
        profile_id, [CrawlDomainSeed(domain=site.domain, category="docs", domain_rank=1)],
        next_crawl_after=now,
    )
    domain, = await CrawlDomain.list_due_by_next_crawl_after_asc(profile_id, now=now, limit=1)
    bundle = await CrawlProfile.require_with_index(profile_id)
    config = get_search_settings().crawl
    entries = await discover_sitemap_urls(
        domain.domain,
        scheme="http",
        timeout_seconds=config.http_timeout_seconds,
        max_urls=config.sitemap_max_urls_per_domain,
        max_sitemap_bytes=config.sitemap_max_bytes,
        url_filter=build_url_filter(bundle.profile, domain),
    )
    assert site.requests == ["/robots.txt", "/pages.xml"]
    assert [entry.url for entry in entries] == [site.start_url + "guide"]
    stats = await CrawlUrl.upsert_from_sitemap(domain.crawl_domain_id, entries)
    assert stats.inserted == 1 and stats.updated == 0
    await CrawlDomain.mark_discovered(domain.crawl_domain_id, datetime.now(UTC))
    return domain


async def test_discover_sitemap_real_http(
    search_client: AsyncClient, unique_id: str, crawl_site: CrawlStrictE2ESite,
) -> None:
    _, profile_id = await create_search_index_and_profile(search_client, search_index_id=make_search_index_slug(unique_id))
    domain = await _discover(profile_id, crawl_site)
    assert await CrawlUrl.count_pending_for_profile(domain.crawl_profile_id) == 1


@pytest.mark.usefixtures("rag_worker", "inference_service", "search_worker")
async def test_crawl_fetch_indexes_sitemap_page_and_search_finds_content(
    search_client: AsyncClient, unique_id: str, crawl_site: CrawlStrictE2ESite,
) -> None:
    index_id, profile_id = await create_search_index_and_profile(
        search_client, search_index_id=make_search_index_slug(unique_id),
    )
    domain = await _discover(profile_id, crawl_site)
    _ = await index_domain(search_client, profile_id, domain, 30)
    assert crawl_site.requests == ["/robots.txt", "/pages.xml", "/guide"]
    hit = await poll_index_search_hits(
        search_client, search_index_id=index_id, query="documentation examples",
        url_domain=crawl_site.domain, content_marker="documentation examples", timeout_seconds=30,
    )
    assert hit == {"url": crawl_site.start_url + "guide", "search_index_id": index_id, "source_type": "platform_index"}
