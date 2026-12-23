import pytest
import pytest_asyncio

from apps.search.config import SearchIntegrationConfig, get_search_settings, reset_search_settings
from apps.search.services.meta import MetaSearchService
from apps.search.services.provider_availability import ProviderAvailabilityStore
from apps.worker_manifest.runtime import wire_worker
from core.clients.redis_client import RedisClient
from core.config import get_settings
from core.search.index_models import SearchIndexCrawlTaxonomy
from tests.fixtures.search_platform import open_search_di
from tests.fixtures.shared_setup import SharedFixture, SharedSetup

_ = wire_worker("search")
import apps.search.tasks.crawl_tasks as _search_crawl_tasks  # noqa: E402, F401

_SEARCH_PROVIDER_AVAILABILITY_SCOPES = ("platform", "company_system")

_TEST_CRAWL_TAXONOMY = SearchIndexCrawlTaxonomy(
    primary_topics=["tech", "other", "documentation"],
    topic_tags=["tech", "software", "other", "documentation", "faq"],
    category_paths=[["tech"], ["other"]],
)


@pytest_asyncio.fixture
async def live_crawl_llm(
    pytestconfig: pytest.Config, shared_setup: SharedSetup, idle_worker_di, frontend_client_http, auth_headers_system,
) -> None:
    if not pytestconfig.getoption("--crawl-live-llm"):
        pytest.skip("Run make test ONLY=crawl to enable live Linnex LLM enrichment")

    async def refresh_catalog() -> None:
        synced = await idle_worker_di.llm_models_service.sync_all_providers()
        assert sum(synced.values()) > 0, "No model catalog available through Router"
        response = await frontend_client_http.post(
            "/frontend/api/platform/llm-model-scores/refresh-cache",
            headers=auth_headers_system, timeout=150.0,
        )
        assert response.status_code == 200, response.status_code
        assert response.json()["count"] > 0, "Router free pool is empty after catalog refresh"

    await shared_setup.once(SharedFixture.live_crawl_llm, refresh_catalog)


@pytest.fixture(autouse=True)
def crawl_taxonomy_for_search_tests(request: pytest.FixtureRequest) -> None:
    """Search taxonomy stub.

    ``monkeypatch`` нельзя объявлять
    параметром фикстуры: иначе он попадает в ``fixturenames`` всех тестов
    worker'а и ломает ``no_test_doubles``.
    """
    if "live_crawl_llm" in request.fixturenames or request.node.get_closest_marker("no_test_doubles") is not None:
        return

    monkeypatch = request.getfixturevalue("monkeypatch")
    if not isinstance(monkeypatch, pytest.MonkeyPatch):
        raise TypeError("monkeypatch fixture must be pytest.MonkeyPatch")

    def _resolve(search_index_id: str) -> SearchIndexCrawlTaxonomy:
        _ = search_index_id
        return _TEST_CRAWL_TAXONOMY

    monkeypatch.setattr(
        "apps.search.services.crawl.page_enrichment_service.resolve_crawl_taxonomy",
        _resolve,
    )


@pytest.fixture(autouse=True)
async def reset_index_provider_availability_before_search_test(request):
    if request.node.get_closest_marker("unit") is not None:
        yield
        return
    redis_client = RedisClient(get_settings().database.redis_url)
    await redis_client.connect()
    prefix = get_search_settings().search.provider_state_key_prefix
    store = ProviderAvailabilityStore(
        redis_client,
        key_prefix=prefix,
        available_ttl_seconds=300,
        unavailable_ttl_seconds=300,
    )
    try:
        for scope_id in _SEARCH_PROVIDER_AVAILABILITY_SCOPES:
            await store.clear("index", scope_id=scope_id)
        yield
    finally:
        await redis_client.close()


@pytest.fixture
async def provider_state_store(unique_id):
    client = RedisClient(get_settings().database.redis_url)
    await client.connect()
    store = ProviderAvailabilityStore(
        client,
        key_prefix=f"test:search:providers:{unique_id}",
        available_ttl_seconds=300,
        unavailable_ttl_seconds=300,
    )
    try:
        yield store
    finally:
        await client.close()


def build_meta_search_service(
    config: SearchIntegrationConfig,
    store: ProviderAvailabilityStore,
    search_di,
) -> MetaSearchService:
    meta = search_di.meta_search_service
    return MetaSearchService(
        config,
        store,
        search_di.billing_service,
        meta._index_provider,
        meta._serp_cache_service,
        meta._rerank_score_cache,
    )


@pytest.fixture
def meta_search_service_builder(search_di):
    def _build(
        config: SearchIntegrationConfig,
        store: ProviderAvailabilityStore,
    ) -> MetaSearchService:
        return build_meta_search_service(config, store, search_di)

    return _build


def make_search_index_slug(unique_id: str) -> str:
    slug = f"idx_{unique_id}".lower().replace("-", "_")
    return slug[:63]


@pytest.fixture
def search_crawl_low_min_extract_chars(monkeypatch):
    monkeypatch.setenv("CRAWL__MIN_EXTRACT_CHARS", "50")
    reset_search_settings()
    yield
    monkeypatch.delenv("CRAWL__MIN_EXTRACT_CHARS", raising=False)
    reset_search_settings()


@pytest_asyncio.fixture
async def crawl_search_di(search_crawl_low_min_extract_chars, setup_database_before_tests):
    _ = search_crawl_low_min_extract_chars, setup_database_before_tests
    async for di in open_search_di():
        yield di


@pytest_asyncio.fixture(scope="session", autouse=True)
async def ensure_platform_search_worker_prerequisites(search_worker_prerequisites) -> None:
    _ = search_worker_prerequisites
