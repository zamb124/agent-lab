"""Local HTTP sources and scoped worker responses for crawl integration tests."""

from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import pytest
from aiohttp import web

from apps.search.models import CrawlEnrichedPageLLMOutput
from apps.search.services.crawl.politeness_service import (
    RATE_LIMIT_KEY_PREFIX,
    ROBOTS_CACHE_KEY_PREFIX,
)
from core.clients.redis_client import RedisClient
from core.types import JsonObject
from tests.fixtures.aiohttp_ephemeral import ephemeral_web_server
from tests.fixtures.llm_runtime import SeedMockLLM
from tests.search.integration.crawl_strict_e2e_support import CrawlLLM, CrawlStrictE2ESite
from tests.search.unit.crawl_enrichment_fixtures import (
    sample_enriched_chunk,
    sample_filter_metadata,
)

_ARTICLE = (
    "Example Domain is reserved by the Internet Assigned Numbers Authority (IANA) for documentation examples. "
    "Authors can illustrate a configuration with these reserved domains without using an actual customer address. "
    "Use the reserved names in sample code and technical manuals. Production services should use their own domain."
)


@asynccontextmanager
async def _site(redis: RedisClient, title: str, marker: str) -> AsyncGenerator[CrawlStrictE2ESite]:
    requests: list[str] = []

    async def article(request: web.Request) -> web.Response:
        requests.append(request.path)
        return web.Response(
            text=f"<html><head><title>{title}</title></head>"
            + f"<body><article><h1>{title}</h1><p>{_ARTICLE}</p></article></body></html>",
            content_type="text/html",
        )

    async def robots(request: web.Request) -> web.Response:
        requests.append(request.path)
        return web.Response(text=f"User-agent: *\nAllow: /\nSitemap: http://{request.host}/pages.xml\n")

    async def sitemap(request: web.Request) -> web.Response:
        requests.append(request.path)
        return web.Response(
            text='<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
            + f"<url><loc>http://{request.host}/guide</loc></url></urlset>",
            content_type="application/xml",
        )

    app = web.Application()
    _ = app.router.add_get("/", article)
    _ = app.router.add_get("/robots.txt", robots)
    _ = app.router.add_get("/pages.xml", sitemap)
    _ = app.router.add_get("/guide", article)
    async with ephemeral_web_server(app) as origin:
        domain = urlsplit(origin).netloc
        # The worker loads robots.txt over HTTPS. This origin serves plain HTTP.
        robots_key = f"{ROBOTS_CACHE_KEY_PREFIX}:{domain}"
        _ = await redis.set(robots_key, "User-agent: *\nAllow: /", ttl=900)
        try:
            yield CrawlStrictE2ESite(domain, f"{origin}/", title, marker, requests)
        finally:
            _ = await redis.delete(robots_key)
            _ = await redis.delete(f"{RATE_LIMIT_KEY_PREFIX}:{domain}")


@pytest.fixture
async def crawl_site(platform_redis_client: RedisClient) -> AsyncIterator[CrawlStrictE2ESite]:
    async with _site(platform_redis_client, "Example Domain", "Example Domain") as site:
        yield site


@pytest.fixture
async def crawl_sites(
    crawl_site: CrawlStrictE2ESite, platform_redis_client: RedisClient,
) -> AsyncIterator[tuple[CrawlStrictE2ESite, ...]]:
    async with _site(platform_redis_client, "IANA reserved domains", "IANA") as second:
        yield crawl_site, second


@pytest.fixture
def crawl_llm(
    mock_llm_redis: SeedMockLLM,
    mock_llm_capture: Callable[[], Awaitable[list[JsonObject]]],
    unique_id: str,
) -> CrawlLLM:
    output = CrawlEnrichedPageLLMOutput(
        page_title=f"Example Domain and IANA reserved domains {unique_id}",
        page_summary=f"Reserved names for documentation examples ({unique_id}).",
        chunks=[sample_enriched_chunk(body=f"{_ARTICLE} Reference {unique_id}.", filter_metadata=sample_filter_metadata(language="en"))],
    )
    return CrawlLLM(output, mock_llm_redis, mock_llm_capture)
