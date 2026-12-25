"""Run individual crawl tasks with a boundary between raw indexing and enrichment."""

from dataclasses import dataclass

import pytest
from httpx2 import AsyncClient

from apps.search.di import SearchDi
from apps.search.models import CrawlJob, CrawlUrl
from apps.search.tasks.crawl_tasks import crawl_enrich_url, crawl_fetch_url
from core.tasks import TaskSpec
from tests.fixtures.taskiq_capture import taskiq_task_name
from tests.search.integration.crawl_strict_e2e_support import (
    CrawlStrictE2ESite,
    create_search_index_and_profile,
    seed_strict_sites,
)


@dataclass(frozen=True)
class RawCrawl:
    index_id: str
    profile_id: str
    job_id: str
    url_id: str

    async def enrich(self, di: SearchDi) -> None:
        _ = await crawl_enrich_url(self.url_id, self.job_id, self.profile_id, di=di)


async def run_layer1_fetch(
    client: AsyncClient, di: SearchDi, site: CrawlStrictE2ESite, unique_id: str, monkeypatch: pytest.MonkeyPatch,
) -> RawCrawl:
    index_id, profile_id = await create_search_index_and_profile(
        client, search_index_id=f"idx_two_stage_{unique_id}", llm_enrichment_enabled=True,
    )
    domain, = await seed_strict_sites(profile_id, (site,))
    job = await CrawlJob.start(profile_id, "manual", schedule_task_id=None)
    recorded: list[tuple[object, ...]] = []

    async def _record(task: TaskSpec | str, *args: object, **kwargs: object) -> None:
        _ = kwargs
        recorded.append((taskiq_task_name(task), *args))

    # Hold the queued task until the test has inspected the raw document.
    with monkeypatch.context() as patch:
        patch.setattr("apps.search.services.crawl.orchestrator_service.enqueue", _record)
        _ = await crawl_fetch_url(domain.crawl_domain_id, job.crawl_job_id, profile_id, 1, di=di)

    job_after = await CrawlJob.get(job.crawl_job_id)
    assert job_after is not None and job_after.urls_indexed == 1
    page = await CrawlUrl.page_for_profile_by_updated_at_desc(
        crawl_profile_id=profile_id, crawl_status="indexed", domain=site.domain, content_type=None,
        primary_topic=None, enriched_only=None, limit=1, offset=0,
    )
    assert page.total == 1
    url_id = page.items[0].crawl_url_id
    assert [task for task in recorded if task[0] == "crawl_enrich_url"] == [
        ("crawl_enrich_url", url_id, job.crawl_job_id, profile_id),
    ]
    return RawCrawl(index_id, profile_id, job.crawl_job_id, url_id)
