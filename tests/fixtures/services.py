"""Use the supervisor's verified endpoints. Standalone pytest probes on first use."""

import asyncio
import os
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

import pytest
import pytest_asyncio

from core.config.models import (
    InferenceInfraConfig,
    InferenceSTTModelEntry,
    InferenceTTSModelEntry,
    InferenceVADModelEntry,
)
from core.models.inference_model import InferenceCatalogEntry, InferenceModel, InferenceModelKind
from scripts.testing.local_models import chat_entry, speech_config
from scripts.testing.resources import Startup, startup_status
from scripts.testing.stack import (
    CENTRIFUGO_ORIGIN,
    StackManifest,
    http_ready,
    taskiq_redis,
    taskiq_stream_ready,
)
from tests.fixtures.shared_setup import SharedSetup, exclusive_slot
from tests.fixtures.test_database_env import TEST_DATABASE_ENV, pop_livekit_proxies


@pytest.fixture
def local_livekit() -> Iterator[None]:
    """Scope the client transport to this meeting, including automatic reconnects."""
    inherited = pop_livekit_proxies(os.environ)
    try:
        yield
    finally:
        os.environ.update(inherited)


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
def inference_service(live_stack: LiveStack) -> None:
    """Проверить процесс Inference. Готовность весов проверяется отдельно."""
    _ = live_stack.http("inference")


def live_speech_entries() -> tuple[InferenceSTTModelEntry, InferenceTTSModelEntry]:
    infra = speech_config()
    return infra.stt_models[0], infra.tts_models[0]


@pytest_asyncio.fixture
async def local_model_slot() -> AsyncIterator[None]:
    """Hold the host lease across warmup, calls and final removal, even outside xdist."""
    async with exclusive_slot("local-model"):
        yield


@asynccontextmanager
async def live_placement(kind: InferenceModelKind, entry: InferenceCatalogEntry) -> AsyncIterator[InferenceModel]:
    """Own one test deployment. Offline deletion drains the runtime and preserves the cache."""
    row = await InferenceModel.create_or_replace(kind=kind, entry=entry)
    try:
        async with asyncio.timeout(420):
            while not (current := await InferenceModel.require(row.model_id)).routable:
                assert current.status not in ("failed", "deleting", "deleted"), (current.api_model_id, current.error)
                await asyncio.sleep(0.25)
        assert current.hf_model_id == entry.hf_model_id and current.kind == kind
        assert current.artifact_digest and len(current.artifact_digest) == 64
        assert current.artifact_revision and current.artifact_revision != "test"
        if not isinstance(entry, InferenceVADModelEntry) and entry.revision:
            assert current.artifact_revision == entry.revision
        yield current
    finally:
        current = await InferenceModel.require(row.model_id)
        if current.status not in ("deleted", "deleting"):
            _ = await current.request_status("deleting")
        async with asyncio.timeout(90):
            while (await InferenceModel.require(row.model_id)).status != "deleted":
                await asyncio.sleep(0.25)
        await row.delete()


@pytest.fixture
def live_replica(local_model_slot: None, inference_service: None, frontend_service: None, setup_database_before_tests: None) -> None:
    """Start placements only after the control plane and the CPU replica are reachable."""


@pytest_asyncio.fixture
async def live_vad_model(live_replica: None) -> AsyncIterator[str]:
    async with live_placement("vad", InferenceInfraConfig().vad_models[0]) as row:
        yield row.api_model_id


@pytest_asyncio.fixture
async def live_chat_model(live_replica: None) -> AsyncIterator[InferenceModel]:
    async with live_placement("chat", chat_entry()) as row:
        yield row


@pytest_asyncio.fixture
async def live_stt_ready(live_replica: None) -> AsyncIterator[InferenceSTTModelEntry]:
    entry = speech_config().stt_models[0]
    async with live_placement("stt", entry):
        yield entry


@pytest_asyncio.fixture
async def live_tts_ready(live_replica: None) -> AsyncIterator[InferenceTTSModelEntry]:
    entry = speech_config().tts_models[0]
    async with live_placement("tts", entry):
        yield entry


@pytest.fixture
def live_speech_ready(
    live_vad_model: str, live_stt_ready: InferenceSTTModelEntry, live_tts_ready: InferenceTTSModelEntry,
) -> tuple[InferenceSTTModelEntry, InferenceTTSModelEntry]:
    """Full duplex journeys require all three audio artifacts."""
    return live_stt_ready, live_tts_ready


@pytest.fixture(scope="session")
def rag_service(live_stack: LiveStack, inference_service: None) -> None:
    """RAG API на 9002 (pgvector, документы, namespace)."""
    _ = inference_service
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
    inference_service: None,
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
        inference_service,
    )
    services = ("flows", "rag", "networkle", "frontend", "sync", "office", "search", "inference", "sandbox")
    return {
        **{name: live_stack.http(name) for name in services},
        "s3_endpoint": TEST_DATABASE_ENV["S3__ENDPOINT_URL"],
    }


@pytest_asyncio.fixture
async def native_window_slot(request: pytest.FixtureRequest) -> AsyncIterator[None]:
    """Reserve focus before the scenario deadline, including application restarts."""
    from tests.scheduling import needs_native_window

    if not needs_native_window(request.node):
        yield
        return

    from tests.ui.desktop.binaries import desktop_binary

    _ = await desktop_binary("linnex-agent-app")
    async with exclusive_slot("desktop-e2e"):
        yield
