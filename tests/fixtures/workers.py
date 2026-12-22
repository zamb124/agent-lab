"""TaskIQ fixtures depend on the same verified processes as HTTP and UI tests."""

import pytest

from scripts.testing.stack import ensure_taskiq_scheduler
from tests.fixtures.services import LiveStack


@pytest.fixture(scope="session")
def taskiq_worker(live_stack: LiveStack, sandbox_services: dict[str, str]) -> None:
    """flows_worker стека: исполняет flow/code задачи (нужны sandbox-сервисы)."""
    _ = sandbox_services
    live_stack.worker("flows_worker")


@pytest.fixture(scope="session")
def rag_worker(live_stack: LiveStack, provider_litserve_service: None) -> None:
    """rag_worker стека: индексация документов в pgvector через provider_litserve."""
    _ = provider_litserve_service
    live_stack.worker("rag_worker")


@pytest.fixture(scope="session")
def search_worker(live_stack: LiveStack, rag_worker: None, rag_service: None, search_service: None) -> None:
    """search_worker стека: crawl orchestrator tick, discover/fetch, RAG ingest по HTTP."""
    _ = rag_worker, rag_service, search_service
    live_stack.worker("search_worker")


@pytest.fixture(scope="session")
def sync_worker(live_stack: LiveStack, frontend_service: None) -> None:
    """sync_worker стека: транскрипция сообщений/звонков, файлы через frontend."""
    _ = frontend_service
    live_stack.worker("sync_worker")


@pytest.fixture(scope="session")
def networkle_worker(live_stack: LiveStack) -> None:
    """networkle_worker (analyze/import) и networkle_summary_worker (daily/period summary)."""
    live_stack.worker("networkle_worker")
    live_stack.worker("networkle_summary_worker")


@pytest.fixture(scope="session")
def shop_worker(live_stack: LiveStack, shop_service: None) -> None:
    """shop_worker стека: пересборка снапшотов витрин, домены, уведомления."""
    _ = shop_service
    live_stack.worker("shop_worker")


@pytest.fixture(scope="session")
def geo_worker(live_stack: LiveStack, geo_service: None) -> None:
    """geo_worker стека: OSM-импорт справочника и графа (bootstrap + тики)."""
    _ = geo_service
    live_stack.worker("geo_worker")


@pytest.fixture(scope="session")
def taskiq_scheduler() -> int:
    return ensure_taskiq_scheduler()
