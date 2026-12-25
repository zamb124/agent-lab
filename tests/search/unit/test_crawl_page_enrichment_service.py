"""Unit tests for CrawlPageEnrichmentService LLM resolution."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from apps.search.config import SearchCrawlEnrichmentConfig
from apps.search.models import (
    CrawlDomain,
    CrawlEnrichedPageLLMOutput,
    CrawlProfile,
    CrawlStructuralSignals,
)
from apps.search.services.crawl.page_enrichment_service import CrawlPageEnrichmentService
from core.ai.models import ResolvedAIModel
from core.ai.providers import LINNEX_LLM_PROVIDER, AICapability
from core.ai.requirements import AIRequestRequirements, AISelection
from core.ai.router_flow import ProxyScope, ProxyTurn
from core.ai.router_routes import FlowPoolGrant, RouterTarget
from core.clients.llm.mock import MockLLM
from core.context import reset_context, set_context
from core.models.context_models import Context
from core.models.identity_models import SYSTEM_COMPANY_ID, Company, User
from core.search.index_models import SearchIndexCrawlTaxonomy
from tests.fixtures.llm_runtime import make_test_llm_runtime
from tests.search.unit.crawl_enrichment_fixtures import sample_enriched_chunk


def _profile(*, enrichment_model: str | None = None) -> CrawlProfile:
    now = datetime.now(UTC)
    return CrawlProfile(
        crawl_profile_id="cr_test",
        search_index_id="runet",
        enabled=True,
        seed_source="manual",
        refresh_interval_seconds=21600,
        max_urls_per_domain_per_tick=1,
        max_domains_per_tick=1,
        max_urls_per_batch=10,
        http_concurrency=2,
        browser_fallback_enabled=False,
        sitemap_stale_after_seconds=86400,
        llm_enrichment_enabled=True,
        enrichment_model=enrichment_model,
        created_at=now,
        updated_at=now,
    )


def _domain() -> CrawlDomain:
    now = datetime.now(UTC)
    return CrawlDomain(
        crawl_domain_id="dom-1",
        crawl_profile_id="cr_test",
        domain="example.com",
        domain_rank=None,
        category="unknown",
        status="active",
        last_discovered_at=None,
        last_crawled_at=None,
        next_crawl_after=now,
        last_error=None,
        created_at=now,
        updated_at=now,
    )


def _taxonomy() -> SearchIndexCrawlTaxonomy:
    return SearchIndexCrawlTaxonomy(
        primary_topics=["tech", "other"],
        topic_tags=["tech", "software", "other"],
        category_paths=[["tech"]],
    )


def test_resolve_enrichment_llm_structured_output_requirements() -> None:
    service = CrawlPageEnrichmentService(
        SearchCrawlEnrichmentConfig(provider=LINNEX_LLM_PROVIDER, model="free"),
        make_test_llm_runtime(),
    )
    resolved_mock = ResolvedAIModel(
        capability=AICapability.LLM_CHAT,
        provider=LINNEX_LLM_PROVIDER,
        model="free",
        cost_origin="platform",
    )
    with patch(
        "apps.search.services.crawl.page_enrichment_service.resolve_ai_model",
        return_value=resolved_mock,
    ) as resolve_mock:
        resolved = service._resolve_enrichment_llm(_profile())

    resolve_mock.assert_called_once()
    call_kwargs = resolve_mock.call_args.kwargs
    requirements = call_kwargs["requirements"]
    assert isinstance(requirements, AIRequestRequirements)
    assert requirements.free_only is True
    assert requirements.structured_output is True
    assert requirements.json_mode is True
    selection = call_kwargs["selection"]
    assert isinstance(selection, AISelection)
    assert selection.provider == LINNEX_LLM_PROVIDER
    assert selection.model == "free"
    assert call_kwargs["include_platform_default"] is False
    assert resolved.provider == LINNEX_LLM_PROVIDER


@pytest.mark.asyncio
async def test_enrich_markdown_uses_signed_system_route(monkeypatch: pytest.MonkeyPatch) -> None:
    llm_runtime = make_test_llm_runtime()
    service = CrawlPageEnrichmentService(
        SearchCrawlEnrichmentConfig(provider=LINNEX_LLM_PROVIDER, model="free"),
        llm_runtime,
    )
    resolved_mock = ResolvedAIModel(
        capability=AICapability.LLM_CHAT,
        provider=LINNEX_LLM_PROVIDER,
        model="free",
        cost_origin="platform",
    )
    llm_output = CrawlEnrichedPageLLMOutput(
        page_title="Title",
        page_summary="summary",
        chunks=[sample_enriched_chunk()],
    )
    turns: list[ProxyTurn] = []

    async def answer(client: MockLLM, _messages: object, *, flow_turn: ProxyTurn, **_kwargs: object) -> CrawlEnrichedPageLLMOutput:
        turns.append(flow_turn)
        monkeypatch.setattr(client, "model", "openrouter:qwen/qwen-2.5-7b-instruct:free")
        return llm_output

    ctx = Context(
        user=User(user_id="worker", name="Worker"), channel="search",
        active_company=Company(company_id=SYSTEM_COMPANY_ID, name="System"),
    )
    with (
        patch.object(service, "_resolve_enrichment_llm", return_value=resolved_mock),
        patch.object(MockLLM, "chat", answer),
        patch(
            "apps.search.services.crawl.page_enrichment_service.resolve_crawl_taxonomy",
            return_value=_taxonomy(),
        ),
    ):
        token = set_context(ctx)
        try:
            enriched = await service.enrich_markdown(
                crawl_job_id="job", crawl_url_id="page",
                markdown="# Title\n\nBody",
                url="https://example.com/",
                profile=_profile(),
                search_index_id="runet",
                crawl_domain_id="dom-1",
                domain=_domain(),
                structural_signals=CrawlStructuralSignals(),
            )
        finally:
            reset_context(token)

    turn, = turns
    assert isinstance(turn, ProxyTurn)
    assert turn.company_id == SYSTEM_COMPANY_ID and turn.initiator == ctx.user.user_id
    assert turn.scope == ProxyScope(kind="crawl_enrichment", namespace=ctx.active_namespace, resource_id="runet")
    assert enriched.enrichment_model == "openrouter:qwen/qwen-2.5-7b-instruct:free"


def test_crawl_denies_unverified_free_and_tenant_grants() -> None:
    scope = ProxyScope(kind="crawl_enrichment", namespace="default", resource_id="runet")
    with pytest.raises(ValueError, match="system company"):
        FlowPoolGrant(company_id="other", user_id="user", project_id="search", egress="direct", proxy_scope=scope)
    with pytest.raises(ValueError, match="verified free pool"):
        RouterTarget(
            company_id=SYSTEM_COMPANY_ID, user_id="user", project_id="search", egress="direct", proxy_scope=scope,
            provider="custom:corp", provider_model="chat", model_id="chat", methods=["chat/completions"],
            endpoint="https://example.com/v1", revision="v1",
        )
    service = CrawlPageEnrichmentService(
        SearchCrawlEnrichmentConfig(provider="openai", model="paid"), make_test_llm_runtime(),
    )
    with pytest.raises(ValueError, match="not free"):
        _ = service._resolve_enrichment_llm(_profile())
