"""Use the supervisor's verified endpoints. Standalone pytest probes on first use."""

from dataclasses import dataclass, field

import pytest

from scripts.testing.resources import Startup, startup_status
from scripts.testing.stack import (
    CENTRIFUGO_ORIGIN,
    StackManifest,
    http_ready,
    taskiq_redis,
    taskiq_stream_ready,
)
from tests.fixtures.shared_setup import SharedSetup
from tests.fixtures.test_database_env import TEST_DATABASE_ENV


@dataclass(frozen=True, slots=True)
class LiveStack:
    manifest: StackManifest
    readiness: Startup | None
    _checked: set[str] = field(default_factory=set, init=False)

    def __post_init__(self) -> None:
        receipt = self.readiness
        if receipt and (receipt.status != "ready" or self.manifest.controller_pid != receipt.pid):
            raise RuntimeError("Test stack not ready or replaced during this run")

    def http(self, name: str) -> str:
        if name == "centrifugo":
            origin = CENTRIFUGO_ORIGIN
            if self.manifest.external.get(name) != f"{origin}/health":
                raise RuntimeError(f"Missing {name} readiness in the test stack")
        else:
            origin = self.manifest.require(name).origin()
        if not self.readiness and name not in self._checked:
            if not http_ready(f"{origin}/health"):
                raise RuntimeError(f"Test service {name} is unavailable at {origin}. Run make test-up")
            self._checked.add(name)
        return origin

    def worker(self, name: str) -> None:
        process = self.manifest.require(name)
        if process.kind != "taskiq" or not process.stream_name:
            raise ValueError(f"{name} is not a TaskIQ worker")
        if not self.readiness and name not in self._checked:
            with taskiq_redis() as client:
                if not taskiq_stream_ready(client, process.stream_name):
                    raise RuntimeError(f"No TaskIQ consumer for {name} on {process.stream_name}. Run make test-up")
            self._checked.add(name)


@pytest.fixture(scope="session")
def live_stack(shared_setup: SharedSetup) -> LiveStack:
    return LiveStack(StackManifest.load(), startup_status(shared_setup.directory, "readiness"))


@pytest.fixture(scope="session")
def flows_service(live_stack: LiveStack, secrets_service: None) -> None:
    """Flows API на 9001 (граф, tools, A2A)."""
    _ = secrets_service
    _ = live_stack.http("flows")


@pytest.fixture(scope="session")
def sandbox_service(live_stack: LiveStack, setup_database_before_tests: None, flows_service: None) -> None:
    """Sandbox: exec всех языков, capabilities, guest-ферма."""
    _ = setup_database_before_tests, flows_service
    _ = live_stack.http("sandbox")


@pytest.fixture(scope="session")
def sandbox_services(live_stack: LiveStack, sandbox_service: None) -> dict[str, str]:
    """Sandbox-контур для тестов capabilities, exec и TaskIQ."""
    _ = sandbox_service
    return {name: live_stack.http(name) for name in ("flows", "sandbox")}


@pytest.fixture(scope="session")
def provider_litserve_service(live_stack: LiveStack) -> None:
    """provider_litserve на 9014 (embeddings/rerank, placeholder backend)."""
    _ = live_stack.http("provider_litserve")


@pytest.fixture(scope="session")
def rag_service(live_stack: LiveStack, provider_litserve_service: None) -> None:
    """RAG API на 9002 (pgvector, документы, namespace)."""
    _ = provider_litserve_service
    _ = live_stack.http("rag")


@pytest.fixture(scope="session")
def wiki_service_http(live_stack: LiveStack, rag_service: None) -> None:
    """Wiki API на 9023 (страницы, доступ, поиск).

    Зависит от RAG: страница индексируется при каждом сохранении, без
    поднятого RAG запись не проходит.
    """
    _ = rag_service
    _ = live_stack.http("wiki")


@pytest.fixture(scope="session")
def voice_service(live_stack: LiveStack) -> None:
    """Voice gateway на 9015 (NETWORKLE transcribe и межсервисные вызовы)."""
    _ = live_stack.http("voice")


@pytest.fixture(scope="session")
def networkle_service(
    live_stack: LiveStack,
    flows_service: None,
    rag_service: None,
    voice_service: None,
    realtime_service: None,
) -> None:
    """NETWORKLE API на 9003 (entities, graph, attachments)."""
    _ = flows_service, rag_service, voice_service, realtime_service
    _ = live_stack.http("networkle")


@pytest.fixture(scope="session")
def frontend_service(live_stack: LiveStack) -> None:
    """Frontend на 9004 (UI, статика, frontend API)."""
    _ = live_stack.http("frontend")


@pytest.fixture(scope="session")
def centrifugo_service(live_stack: LiveStack) -> None:
    """Centrifugo user WS на 19000."""
    _ = live_stack.http("centrifugo")


@pytest.fixture(scope="session")
def realtime_service(live_stack: LiveStack, centrifugo_service: None) -> None:
    """Bus PlatformEvent на 9025."""
    _ = centrifugo_service
    _ = live_stack.http("realtime")


@pytest.fixture(scope="session")
def sync_service(live_stack: LiveStack, realtime_service: None) -> None:
    """Sync на 9005 (чат, Git). User WS — Centrifugo."""
    _ = realtime_service
    _ = live_stack.http("sync")


@pytest.fixture(scope="session")
def worktracker_http_service(live_stack: LiveStack, setup_database_before_tests: None) -> None:
    """Worktracker на 9021 (WorkItem API)."""
    _ = setup_database_before_tests
    _ = live_stack.http("worktracker")


@pytest.fixture(scope="session")
def secrets_service(live_stack: LiveStack, setup_database_before_tests: None) -> None:
    """Secrets/Variables на 9022 (@var: ссылки company variables)."""
    _ = setup_database_before_tests
    _ = live_stack.http("secrets")


@pytest.fixture(scope="session")
def scheduler_service(live_stack: LiveStack, setup_database_before_tests: None) -> None:
    """Scheduler control-plane на 9006 (расписания компании)."""
    _ = setup_database_before_tests
    _ = live_stack.http("scheduler")


@pytest.fixture(scope="session")
def office_service(live_stack: LiveStack) -> None:
    """Documents/Office на 9008 (OnlyOffice BFF)."""
    _ = live_stack.http("office")


@pytest.fixture(scope="session")
def search_service(live_stack: LiveStack) -> None:
    """Search MCP на 9010."""
    _ = live_stack.http("search")


@pytest.fixture(scope="session")
def shop_service(live_stack: LiveStack, setup_database_before_tests: None, storefront_loopback: None) -> None:
    """Shop на 9027 (витрины и агрегатор; slug-хосты — *.lvh.me)."""
    _ = setup_database_before_tests, storefront_loopback
    _ = live_stack.http("shop")


@pytest.fixture(scope="session")
def geo_service(live_stack: LiveStack, setup_database_before_tests: None) -> None:
    """Geo на 9028 (PostGIS+pgRouting; shop дёргает его за маршрутами)."""
    _ = setup_database_before_tests
    _ = live_stack.http("geo")


@pytest.fixture(scope="session")
def stock_service(live_stack: LiveStack, setup_database_before_tests: None) -> None:
    """Stock на 9026 (складской учёт: локации, товары, перемещения)."""
    _ = setup_database_before_tests
    _ = live_stack.http("stock")


@pytest.fixture(scope="session")
def nominatim_service(live_stack: LiveStack, setup_database_before_tests: None) -> None:
    """Эмулятор Nominatim на 18098 — провайдер геокодинга стека."""
    _ = setup_database_before_tests
    _ = live_stack.http("nominatim")


@pytest.fixture(scope="session")
def osm_extract_service(live_stack: LiveStack, setup_database_before_tests: None) -> None:
    """Эмулятор OSM-зеркала экстрактов на 18099 (HEAD+GET, Last-Modified)."""
    _ = setup_database_before_tests
    _ = live_stack.http("osm_extract")


@pytest.fixture(scope="session")
def all_services(
    live_stack: LiveStack,
    sandbox_service: None,
    rag_service: None,
    networkle_service: None,
    frontend_service: None,
    sync_service: None,
    office_service: None,
    search_service: None,
    provider_litserve_service: None,
) -> dict[str, str]:
    """Проверяет готовность всех сервисов платформы для полных E2E тестов."""
    _ = (
        sandbox_service,
        rag_service,
        networkle_service,
        frontend_service,
        sync_service,
        office_service,
        search_service,
        provider_litserve_service,
    )
    services = ("flows", "rag", "networkle", "frontend", "sync", "office", "search", "provider_litserve", "sandbox")
    return {
        **{name: live_stack.http(name) for name in services},
        "s3_endpoint": TEST_DATABASE_ENV["S3__ENDPOINT_URL"],
    }
