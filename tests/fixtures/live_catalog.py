"""Publish a real Router catalog once per test database, including live Crawl."""

from collections.abc import Awaitable, Callable

import pytest
from pydantic import TypeAdapter

from apps.flows.di import FlowsDi
from tests.fixtures.service_processes import ServiceProcesses
from tests.fixtures.shared_setup import SharedFixture, SharedSetup

type SyncCatalog = Callable[[], Awaitable[dict[str, int]]]
_COUNTS = TypeAdapter(dict[str, int])


@pytest.fixture
def synced_live_catalog(shared_setup: SharedSetup, service_processes: ServiceProcesses) -> SyncCatalog:
    """Only the elected publisher opens Flows. A disabled crawl never contacts providers."""
    async def publish() -> str:
        di = await service_processes.di(FlowsDi)
        counts = await di.llm_models_service.sync_all_providers()
        assert isinstance(counts, dict)
        assert sum(counts.values()) > 0, "No model catalog available through Router"
        return _COUNTS.dump_json(counts).decode()

    async def read() -> dict[str, int]:
        snapshot = await shared_setup.catalog(SharedFixture.synced_live_catalog, publish)
        return _COUNTS.validate_json(snapshot, strict=True)

    return read
