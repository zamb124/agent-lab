"""Shared helpers for strict crawl E2E (real HTTP, TaskIQ, RAG, optional Linnex LLM)."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, TypedDict

from apps.search.models import (
    CrawlDomain,
    CrawlDomainSeed,
    CrawlJob,
    CrawlProfile,
    CrawlStatusCount,
    CrawlUrl,
    SitemapEntry,
)
from core.logging import enter_request_scope, exit_request_scope
from tests.search.integration.snippet_support import strip_snippet_highlight

if TYPE_CHECKING:
    from httpx2 import AsyncClient


CRAWL_STRICT_ENRICHMENT_MODEL = "free"


@dataclass(frozen=True)
class CrawlStrictE2ESite:
    domain: str
    start_url: str
    search_query: str
    content_marker: str


CRAWL_STRICT_E2E_SITES: tuple[CrawlStrictE2ESite, ...] = (
    CrawlStrictE2ESite(
        domain="example.com",
        start_url="https://example.com/",
        search_query="Example Domain",
        content_marker="Example Domain",
    ),
    CrawlStrictE2ESite(
        domain="iana.org",
        start_url="https://www.iana.org/domains/reserved",
        search_query="Internet Assigned Numbers Authority reserved domains",
        content_marker="IANA",
    ),
)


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
            "max_domains_per_tick": len(CRAWL_STRICT_E2E_SITES),
            "browser_fallback_enabled": False,
        },
    )
    assert create_profile.status_code == 201

    if llm_enrichment_enabled:
        await CrawlProfile.update_llm_enrichment_enabled_and_model(
            crawl_profile_id,
            llm_enrichment_enabled=True,
            enrichment_model=CRAWL_STRICT_ENRICHMENT_MODEL,
        )

    return search_index_id, crawl_profile_id


async def seed_strict_sites(
    crawl_profile_id: str,
) -> None:
    seeds = [
        CrawlDomainSeed(domain=site.domain, category="strict_e2e", domain_rank=index + 1)
        for index, site in enumerate(CRAWL_STRICT_E2E_SITES)
    ]
    await CrawlDomain.upsert_seed_batch(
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
    for site in CRAWL_STRICT_E2E_SITES:
        domain = domain_by_name[site.domain]
        _ = await CrawlUrl.upsert_from_sitemap(
            domain.crawl_domain_id,
            [SitemapEntry(url=site.start_url)],
        )
        await CrawlDomain.mark_discovered(
            domain.crawl_domain_id,
            discovered_at,
        )


async def queue_crawl_orchestrator_tick(search_client: AsyncClient, crawl_profile_id: str) -> None:
    response = await search_client.post(
        "/search/api/v1/crawl/jobs",
        json={"crawl_profile_id": crawl_profile_id},
    )
    assert response.status_code == 202
    assert response.json()["status"] == "queued"


async def queue_crawl_fetch_for_all_domains(
    search_client: AsyncClient,
    crawl_profile_id: str,
) -> None:
    domain_page = await CrawlDomain.page_by_domain_asc(
        crawl_profile_id=crawl_profile_id,
        status=None,
        limit=50,
        offset=0,
    )
    assert domain_page.items
    for domain in domain_page.items:
        await queue_domain(search_client, crawl_profile_id, domain.crawl_domain_id)


async def queue_domain(search_client: AsyncClient, profile_id: str, domain_id: str) -> str:
    response = await search_client.post(
        f"/search/api/v1/crawl/domains/{domain_id}/run",
        params={"crawl_profile_id": profile_id},
    )
    assert response.status_code == 202
    payload = response.json()
    assert payload["status"] == "queued"
    assert payload["action"] in ("fetch", "discover")
    assert payload["crawl_domain_id"] == domain_id
    assert payload["crawl_profile_id"] == profile_id
    assert payload["crawl_job_id"]
    return payload["crawl_job_id"]


async def index_example_domain(
    search_client: AsyncClient, search_index_id: str, *, enrich: bool,
) -> tuple[str, str, str, str]:
    index_id, profile_id = await create_search_index_and_profile(
        search_client, search_index_id=search_index_id, llm_enrichment_enabled=enrich,
    )
    now = datetime.now(UTC)
    await CrawlDomain.upsert_seed_batch(
        profile_id,
        [CrawlDomainSeed(domain="example.com", category="docs", domain_rank=1)],
        next_crawl_after=now,
    )
    domain, = await CrawlDomain.list_due_by_next_crawl_after_asc(profile_id, now=now, limit=1)
    job_id = await queue_domain(search_client, profile_id, domain.crawl_domain_id)
    await poll_crawl_job_metric(
        search_client, crawl_profile_id=profile_id, crawl_job_id=job_id,
        metric="urls_indexed", min_value=1, timeout_seconds=90.0,
    )
    return index_id, profile_id, domain.crawl_domain_id, job_id


def _indexed_count_from_status_counts(
    status_counts: list[CrawlStatusCount],
) -> int:
    for row in status_counts:
        if row.status == "indexed":
            return int(row.count)
    return 0


async def poll_indexed_url_count(
    search_client: AsyncClient,
    *,
    crawl_profile_id: str,
    min_indexed: int,
    timeout_seconds: float,
    retry_ticks: int = 2,
) -> list[dict[str, object]]:
    deadline = time.monotonic() + timeout_seconds
    last_total = 0
    ticks_sent = 0
    while time.monotonic() < deadline:
        status_counts = await CrawlUrl.status_counts_for_profile(
            crawl_profile_id
        )
        last_total = _indexed_count_from_status_counts(status_counts)
        if last_total >= min_indexed:
            page = await CrawlUrl.page_for_profile_by_updated_at_desc(
                crawl_profile_id=crawl_profile_id,
                crawl_status="indexed",
                domain=None,
                content_type=None,
                primary_topic=None,
                enriched_only=None,
                limit=200,
                offset=0,
            )
            items = [item.model_dump(mode="json") for item in page.items]
            response = await search_client.get(
                "/search/api/v1/crawl/urls",
                params={
                    "crawl_profile_id": crawl_profile_id,
                    "crawl_status": "indexed",
                    "limit": 200,
                },
            )
            assert response.status_code == 200, response.text
            assert int(response.json()["total"]) >= min_indexed
            return items
        if ticks_sent < retry_ticks and time.monotonic() + 30.0 < deadline:
            await queue_crawl_fetch_for_all_domains(
                search_client,
                crawl_profile_id,
            )
            ticks_sent += 1
        await asyncio.sleep(2.0)
    status_summary = await CrawlUrl.status_counts_for_profile(
        crawl_profile_id
    )
    raise AssertionError(
        f"crawl strict E2E timeout: expected >={min_indexed} indexed urls, "
        f"got {last_total}; status_counts={status_summary!r}"
    )


async def poll_crawl_job_metric(
    search_client: AsyncClient,
    *,
    crawl_profile_id: str,
    crawl_job_id: str,
    metric: str,
    min_value: int,
    timeout_seconds: float,
) -> dict[str, object]:
    deadline = time.monotonic() + timeout_seconds
    last_seen = 0
    while time.monotonic() < deadline:
        response = await search_client.get(f"/search/api/v1/crawl/jobs/{crawl_job_id}")
        assert response.status_code == 200
        job = response.json()
        assert job["crawl_job_id"] == crawl_job_id
        assert job["crawl_profile_id"] == crawl_profile_id
        assert job["errors"] == 0, job
        last_seen = int(job[metric])
        if last_seen >= min_value:
            return job
        await asyncio.sleep(2.0)
    raise AssertionError(
        f"crawl job {crawl_job_id} metric timeout: {metric}>={min_value}, last={last_seen}"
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
            payload = response.json()
            index_status = payload.get("providers", {}).get("index", {})
            if index_status.get("ok") is True and payload.get("results"):
                for item in payload["results"]:
                    url = item.get("url", "")
                    if url_domain not in url:
                        continue
                    snippet = strip_snippet_highlight(item.get("snippet", ""))
                    title = item.get("title", "")
                    haystack = f"{snippet} {title}".lower()
                    if content_marker.lower() in haystack:
                        return item
        await asyncio.sleep(1.0)
    raise AssertionError(
        f"index search timeout index={search_index_id!r} domain={url_domain!r} "
        f"marker={content_marker!r} last_status={last_status}"
    )


async def assert_layer1_urls_without_enrichment(indexed_urls: list[dict[str, object]]) -> None:
    domains_seen: set[str] = set()
    for item in indexed_urls:
        assert item["crawl_status"] == "indexed"
        assert item["document_id"] is not None
        assert item["enriched_content_hash"] is None
        assert item["enrichment_model"] is None
        domain = item["domain"]
        assert isinstance(domain, str)
        domains_seen.add(domain)
    for site in CRAWL_STRICT_E2E_SITES:
        assert site.domain in domains_seen


async def enable_llm_enrichment_layer(
    search_di,
    crawl_profile_id: str,
) -> int:
    await CrawlProfile.update_llm_enrichment_enabled_and_model(
        crawl_profile_id,
        llm_enrichment_enabled=True,
        enrichment_model=CRAWL_STRICT_ENRICHMENT_MODEL,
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
) -> list[dict[str, object]]:
    deadline = time.monotonic() + timeout_seconds
    last_count = 0
    while time.monotonic() < deadline:
        response = await search_client.get(
            "/search/api/v1/crawl/urls",
            params={"crawl_profile_id": crawl_profile_id, "limit": 200},
        )
        assert response.status_code == 200
        items = response.json()["items"]
        enriched_items = [
            item
            for item in items
            if item.get("enriched_content_hash") and item.get("enrichment_model")
        ]
        last_count = len(enriched_items)
        if last_count >= min_enriched:
            return enriched_items
        await asyncio.sleep(3.0)
    raise AssertionError(
        f"crawl enrichment timeout: expected >={min_enriched} enriched urls, got {last_count}"
    )
