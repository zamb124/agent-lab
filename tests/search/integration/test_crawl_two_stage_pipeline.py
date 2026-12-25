"""Check the raw index before enrichment, after success and after an invalid model response."""

import pytest
from httpx2 import AsyncClient
from pydantic import ValidationError

from apps.search.crawl.enrichment_skip import compute_enriched_content_hash
from apps.search.di import SearchDi
from apps.search.models import CrawlEnrichedPage, CrawlJob, CrawlUrl
from tests.search.integration.crawl_strict_e2e_support import (
    CrawlLLM,
    CrawlStrictE2ESite,
    poll_index_search_hits,
)
from tests.search.integration.crawl_two_stage_support import RawCrawl, run_layer1_fetch

pytestmark = [
    pytest.mark.integration,
    pytest.mark.timeout(180, func_only=True),
    pytest.mark.asyncio,
    pytest.mark.usefixtures("rag_worker", "inference_service", "search_system_context"),
]


@pytest.fixture
async def raw_crawl(
    search_client: AsyncClient, search_di: SearchDi, crawl_site: CrawlStrictE2ESite,
    unique_id: str, monkeypatch: pytest.MonkeyPatch, crawl_llm: CrawlLLM,
) -> RawCrawl:
    raw = await run_layer1_fetch(search_client, search_di, crawl_site, unique_id, monkeypatch)
    assert await crawl_llm.capture() == []
    return raw


async def assert_searchable(
    client: AsyncClient, raw: RawCrawl, site: CrawlStrictE2ESite, enriched_title: str | None = None,
) -> None:
    hit = await poll_index_search_hits(
        client, search_index_id=raw.index_id, query=enriched_title or "documentation examples",
        url_domain=site.domain, content_marker=enriched_title or site.content_marker, timeout_seconds=90.0,
    )
    assert hit["search_index_id"] == raw.index_id
    assert hit["source_type"] == "platform_index"
    assert site.domain in hit["url"]


async def test_layer1_indexes_and_search_before_enrichment_with_llm_flag_enabled(
    search_client: AsyncClient, crawl_site: CrawlStrictE2ESite, raw_crawl: RawCrawl,
) -> None:
    crawl_url = await CrawlUrl.get(raw_crawl.url_id)
    assert crawl_url is not None
    assert crawl_url.crawl_status == "indexed"
    assert crawl_url.document_id is not None
    assert crawl_url.enriched_content_hash is None
    assert crawl_url.enrichment_model is None

    url, _, markdown, title, content_hash, _ = await CrawlUrl.require_layer1_snapshot(raw_crawl.url_id)
    assert url == crawl_site.start_url
    assert len(markdown.strip()) >= 50
    assert title.strip()
    assert content_hash.strip()
    await assert_searchable(search_client, raw_crawl, crawl_site)


async def test_layer2_enrich_uses_stored_markdown_without_http_refetch(
    search_client: AsyncClient, search_di: SearchDi, crawl_site: CrawlStrictE2ESite,
    raw_crawl: RawCrawl, crawl_llm: CrawlLLM,
) -> None:
    _, _, markdown, *_ = await CrawlUrl.require_layer1_snapshot(raw_crawl.url_id)
    assert len(markdown.strip()) >= 50
    await crawl_llm.prepare()
    await raw_crawl.enrich(search_di)

    prompt, = await crawl_llm.prompts()
    assert prompt.endswith(markdown)
    assert crawl_site.requests == ["/"]
    enriched_page = CrawlEnrichedPage.from_llm_output(
        crawl_llm.output, enrichment_model="mock-gpt-4", enrichment_prompt_version="structured",
    )
    crawl_url = await CrawlUrl.get(raw_crawl.url_id)
    assert crawl_url is not None
    assert crawl_url.crawl_status == "indexed"
    assert crawl_url.enriched_content_hash == compute_enriched_content_hash(enriched_page)
    assert crawl_url.enrichment_model == enriched_page.enrichment_model
    job = await CrawlJob.get(raw_crawl.job_id)
    assert job is not None and job.urls_enriched == 1
    await assert_searchable(search_client, raw_crawl, crawl_site, crawl_llm.output.page_title)


async def test_layer2_enrichment_failure_preserves_layer1_index_and_search(
    search_client: AsyncClient, search_di: SearchDi, crawl_site: CrawlStrictE2ESite,
    raw_crawl: RawCrawl, crawl_llm: CrawlLLM,
) -> None:
    await crawl_llm.seed([crawl_llm.output.model_dump_json(exclude={"page_summary"})])
    with pytest.raises(ValidationError, match="page_summary"):
        await raw_crawl.enrich(search_di)
    assert len(await crawl_llm.prompts()) == 1
    crawl_url = await CrawlUrl.get(raw_crawl.url_id)
    assert crawl_url is not None
    assert crawl_url.crawl_status == "indexed"
    assert crawl_url.document_id is not None
    assert crawl_url.enriched_content_hash is None
    assert crawl_url.last_error is not None and "page_summary" in crawl_url.last_error
    job = await CrawlJob.get(raw_crawl.job_id)
    assert job is not None and job.urls_enrichment_failed == 1
    await assert_searchable(search_client, raw_crawl, crawl_site)


async def test_full_two_stage_pipeline_search_after_raw_then_after_enriched(
    search_client: AsyncClient, search_di: SearchDi, crawl_site: CrawlStrictE2ESite,
    raw_crawl: RawCrawl, crawl_llm: CrawlLLM,
) -> None:
    await assert_searchable(search_client, raw_crawl, crawl_site)
    await crawl_llm.prepare()
    await raw_crawl.enrich(search_di)
    await assert_searchable(search_client, raw_crawl, crawl_site, crawl_llm.output.page_title)
    crawl_url = await CrawlUrl.get(raw_crawl.url_id)
    assert crawl_url is not None
    assert crawl_url.enriched_content_hash is not None
    assert crawl_url.crawl_status == "indexed"
