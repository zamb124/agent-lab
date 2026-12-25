"""Shared helpers for strict crawl E2E (real HTTP, TaskIQ, RAG, MockLLM)."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, TypedDict

from apps.search.models import (
    CrawlDomain,
    CrawlDomainRunResponse,
    CrawlDomainSeed,
    CrawlEnrichedPageLLMOutput,
    CrawlJob,
    CrawlProfile,
    CrawlStatusCount,
    CrawlUrl,
    CrawlUrlListItem,
    SitemapEntry,
)
from core.logging import enter_request_scope, exit_request_scope
from core.pagination import OffsetPage
from core.search.models import MetaSearchResponse
from core.types import JsonObject, parse_json_object
from tests.search.integration.snippet_support import strip_snippet_highlight

if TYPE_CHECKING:
    from httpx2 import AsyncClient

    from apps.search.di import SearchDi
    from tests.fixtures.llm_runtime import SeedMockLLM


_MOCK_MODEL = "mock-gpt-4"


@dataclass(frozen=True)
class CrawlStrictE2ESite:
    domain: str
    start_url: str
    search_query: str
    content_marker: str
    requests: list[str]


@dataclass(frozen=True)
class CrawlLLM:
    output: CrawlEnrichedPageLLMOutput
    seed: SeedMockLLM
    capture: Callable[[], Awaitable[list[JsonObject]]]

    async def prepare(self, count: int = 1) -> None:
        # Parallel backfill can consume the two responses in either order.
        await self.seed([self.output.model_dump_json()] * count)

    async def prompts(self) -> list[str]:
        calls = await self.capture()
        prompts: list[str] = []
        for call in calls:
            assert call["model"] == _MOCK_MODEL
            messages = call["messages"]
            assert isinstance(messages, list)
            _, user = messages
            assert isinstance(user, dict) and user["role"] == "user"
            text = user["text"]
            assert isinstance(text, str)
            prompts.append(text)
        return prompts

    async def verify(self, items: list[CrawlUrlListItem], *sites: CrawlStrictE2ESite) -> None:
        prompts = await self.prompts()
        assert len(prompts) == len(items) == len(sites)
        assert {item.domain for item in items} == {site.domain for site in sites}
        for site in sites:
            prefix = f"URL: {site.start_url}\nDomain: {site.domain}\n"
            assert any(prompt.startswith(prefix) and site.content_marker in prompt for prompt in prompts)
        for item in items:
            assert item.crawl_status == "indexed"
            assert item.enrichment_model == _MOCK_MODEL
            assert item.enriched_content_hash
            assert item.enrichment_prompt_version == "structured"
            assert item.enrichment_snapshot is not None
            assert item.enrichment_snapshot.page_title == self.output.page_title
            assert item.enrichment_snapshot.page_summary == self.output.page_summary


async def create_search_index_and_profile(
    search_client: AsyncClient,
    *,
    search_index_id: str,
    llm_enrichment_enabled: bool = False,
) -> tuple[str, str]:
    crawl_profile_id = f"cr_{search_index_id}"[:64]

    create_index = await search_client.post(
        "/search/api/v1/search-indexes",
        json={
            "search_index_id": search_index_id,
            "display_name": f"Crawl strict {search_index_id}",
            "rag_namespace_id": f"{search_index_id}:ns",
            "rag_collection_id": search_index_id,
        },
    )
    assert create_index.status_code == 201

    create_profile = await search_client.post(
        "/search/api/v1/crawl/profiles",
        json={
            "crawl_profile_id": crawl_profile_id,
            "search_index_id": search_index_id,
            "seed_source": "manual",
            "max_urls_per_domain_per_tick": 1,
            "max_domains_per_tick": 2,
            "browser_fallback_enabled": False,
        },
    )
    assert create_profile.status_code == 201

    if llm_enrichment_enabled:
        await CrawlProfile.update_llm_enrichment_enabled_and_model(
            crawl_profile_id,
            llm_enrichment_enabled=True,
            enrichment_model=None,
        )

    return search_index_id, crawl_profile_id


async def seed_strict_sites(crawl_profile_id: str, sites: tuple[CrawlStrictE2ESite, ...]) -> list[CrawlDomain]:
    seeds = [
        CrawlDomainSeed(domain=site.domain, category="strict_e2e", domain_rank=index + 1)
        for index, site in enumerate(sites)
    ]
    _ = await CrawlDomain.upsert_seed_batch(
        crawl_profile_id,
        seeds,
        next_crawl_after=datetime.now(UTC),
    )
    domain_page = await CrawlDomain.page_by_domain_asc(
        crawl_profile_id=crawl_profile_id,
        status=None,
        limit=50,
        offset=0,
    )
    domain_by_name = {domain.domain: domain for domain in domain_page.items}
    discovered_at = datetime.now(UTC)
    for site in sites:
        domain = domain_by_name[site.domain]
        _ = await CrawlUrl.upsert_from_sitemap(
            domain.crawl_domain_id,
            [SitemapEntry(url=site.start_url)],
        )
        await CrawlDomain.mark_discovered(
            domain.crawl_domain_id,
            discovered_at,
        )
    return list(domain_page.items)


async def queue_domain(search_client: AsyncClient, profile_id: str, domain_id: str) -> str:
    response = await search_client.post(
        f"/search/api/v1/crawl/domains/{domain_id}/run",
        params={"crawl_profile_id": profile_id},
    )
    assert response.status_code == 202
    payload = CrawlDomainRunResponse.model_validate_json(response.content)
    assert payload.status == "queued"
    assert payload.action in ("fetch", "discover")
    assert payload.crawl_domain_id == domain_id
    assert payload.crawl_profile_id == profile_id
    assert payload.crawl_job_id
    return payload.crawl_job_id


async def index_domain(
    search_client: AsyncClient, profile_id: str, domain: CrawlDomain, timeout_seconds: float,
) -> str:
    job_id = await queue_domain(search_client, profile_id, domain.crawl_domain_id)
    _ = await poll_crawl_job_metric(
        search_client, crawl_profile_id=profile_id, crawl_job_id=job_id,
        metric="urls_indexed", min_value=1, timeout_seconds=timeout_seconds, domain=domain.domain,
    )
    return job_id


async def index_enriched_site(
    search_client: AsyncClient, search_index_id: str, site: CrawlStrictE2ESite,
) -> tuple[str, str, str, str]:
    index_id, profile_id = await create_search_index_and_profile(
        search_client, search_index_id=search_index_id, llm_enrichment_enabled=True,
    )
    domain, = await seed_strict_sites(profile_id, (site,))
    job_id = await index_domain(search_client, profile_id, domain, 90.0)
    return index_id, profile_id, domain.crawl_domain_id, job_id


def _indexed_count_from_status_counts(
    status_counts: list[CrawlStatusCount],
) -> int:
    for row in status_counts:
        if row.status == "indexed":
            return int(row.count)
    return 0


async def index_strict_sites(
    search_client: AsyncClient, sites: tuple[CrawlStrictE2ESite, ...], *, crawl_profile_id: str, timeout_seconds: float,
) -> list[CrawlUrlListItem]:
    """One fetch per seeded domain. Rediscovery can add a second URL for the faster site."""
    domains = await seed_strict_sites(crawl_profile_id, sites)
    expected = {site.domain for site in sites}
    assert {row.domain for row in domains} == expected

    async with asyncio.TaskGroup() as jobs:
        for domain in domains:
            _ = jobs.create_task(index_domain(search_client, crawl_profile_id, domain, timeout_seconds))

    counts = await CrawlUrl.status_counts_for_profile(crawl_profile_id)
    assert _indexed_count_from_status_counts(counts) >= len(expected)
    page = await CrawlUrl.page_for_profile_by_updated_at_desc(
        crawl_profile_id=crawl_profile_id, crawl_status="indexed", domain=None,
        content_type=None, primary_topic=None, enriched_only=None, limit=200, offset=0,
    )
    response = await search_client.get(
        "/search/api/v1/crawl/urls",
        params={"crawl_profile_id": crawl_profile_id, "crawl_status": "indexed", "limit": 200},
    )
    assert response.status_code == 200, response.text
    payload = OffsetPage[CrawlUrlListItem].model_validate_json(response.content)
    assert payload.total >= len(expected)
    assert expected <= {item.domain for item in payload.items}
    return list(page.items)


async def poll_crawl_job_metric(
    search_client: AsyncClient,
    *,
    crawl_profile_id: str,
    crawl_job_id: str,
    metric: str,
    min_value: int,
    timeout_seconds: float,
    domain: str | None = None,
) -> JsonObject:
    deadline = time.monotonic() + timeout_seconds
    last_seen = 0
    while time.monotonic() < deadline:
        response = await search_client.get(f"/search/api/v1/crawl/jobs/{crawl_job_id}")
        assert response.status_code == 200
        job = parse_json_object(response.text)
        assert job["crawl_job_id"] == crawl_job_id
        assert job["crawl_profile_id"] == crawl_profile_id
        assert job["errors"] == 0, (domain, job)
        value = job[metric]
        assert isinstance(value, int)
        last_seen = value
        if last_seen >= min_value:
            return job
        await asyncio.sleep(0.25)
    raise AssertionError(
        f"crawl job {crawl_job_id} domain={domain} metric timeout: {metric}>={min_value}, last={last_seen}"
    )


class SearchHit(TypedDict):
    url: str
    source_type: str
    search_index_id: str


async def poll_index_search_hits(
    search_client: AsyncClient,
    *,
    search_index_id: str,
    query: str,
    url_domain: str,
    content_marker: str,
    timeout_seconds: float,
) -> SearchHit:
    deadline = time.monotonic() + timeout_seconds
    last_status: int | None = None
    while time.monotonic() < deadline:
        response = await search_client.post(
            "/search/api/v1/search",
            json={
                "query": query,
                "limit": 5,
                "providers": ["index"],
                "index_ids": [search_index_id],
            },
        )
        last_status = response.status_code
        if response.status_code == 200:
            payload = MetaSearchResponse.model_validate_json(response.content)
            index_status = payload.providers.get("index")
            if index_status and index_status.ok:
                for item in payload.results:
                    if url_domain not in item.url:
                        continue
                    snippet = strip_snippet_highlight(item.snippet)
                    if content_marker.lower() in f"{snippet} {item.title}".lower():
                        index_id = item.search_index_id
                        assert index_id is not None and index_id == search_index_id
                        return SearchHit(url=item.url, source_type=item.source_type, search_index_id=index_id)
        await asyncio.sleep(1.0)
    raise AssertionError(
        f"index search timeout index={search_index_id!r} domain={url_domain!r} "
        + f"marker={content_marker!r} last_status={last_status}"
    )


def assert_layer1_urls_without_enrichment(
    indexed_urls: list[CrawlUrlListItem], sites: tuple[CrawlStrictE2ESite, ...],
) -> None:
    assert {item.domain for item in indexed_urls} == {site.domain for site in sites}
    for item in indexed_urls:
        assert item.crawl_status == "indexed"
        assert item.document_id is not None
        assert item.enriched_content_hash is None
        assert item.enrichment_model is None


async def enable_llm_enrichment_layer(
    search_di: SearchDi,
    crawl_profile_id: str,
) -> int:
    await CrawlProfile.update_llm_enrichment_enabled_and_model(
        crawl_profile_id,
        llm_enrichment_enabled=True,
        enrichment_model=None,
    )
    missing_count = await CrawlUrl.requeue_indexed_missing_enrichment(
        crawl_profile_id
    )
    if missing_count < 1:
        raise AssertionError(f"expected indexed urls missing enrichment, got {missing_count}")
    backfill_job = await CrawlJob.start(
        crawl_profile_id,
        "manual",
        schedule_task_id=None,
    )
    scope = enter_request_scope(
        request_id=backfill_job.crawl_job_id, trace_id=backfill_job.crawl_job_id, service_name="search",
    )
    try:
        enqueued = await search_di.crawl_orchestrator_service.enqueue_enrichment_backfill(
            crawl_profile_id, backfill_job.crawl_job_id, limit=missing_count,
        )
    finally:
        exit_request_scope(scope)
    if enqueued < 1:
        raise AssertionError(f"expected enrichment tasks enqueued, got {enqueued}")
    return enqueued


async def poll_enriched_urls(
    search_client: AsyncClient,
    *,
    crawl_profile_id: str,
    min_enriched: int,
    timeout_seconds: float,
    required_domains: frozenset[str] | None = None,
) -> list[CrawlUrlListItem]:
    deadline = time.monotonic() + timeout_seconds
    last_count = 0
    expected = required_domains or frozenset[str]()
    missing = expected
    while time.monotonic() < deadline:
        response = await search_client.get(
            "/search/api/v1/crawl/urls",
            params={"crawl_profile_id": crawl_profile_id, "limit": 200},
        )
        assert response.status_code == 200
        items = OffsetPage[CrawlUrlListItem].model_validate_json(response.content).items
        for item in items:
            assert not item.last_error, (item.domain, item.last_error)
        enriched_items = [
            item
            for item in items
            if item.enriched_content_hash and item.enrichment_model
        ]
        last_count = len(enriched_items)
        missing = expected.difference(item.domain for item in enriched_items)
        if last_count >= min_enriched and not missing:
            return list(enriched_items)
        await asyncio.sleep(0.25)
    raise AssertionError(
        f"crawl enrichment timeout: expected >={min_enriched} enriched urls, got {last_count}, missing={sorted(missing)}"
    )
