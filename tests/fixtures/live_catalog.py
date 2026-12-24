"""Publish a real Router catalog once per test database, including live Crawl."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

import pytest
from pydantic import TypeAdapter

from apps.flows.di import FlowsDi
from core.ai.adapters.catalog_base import AIProviderAdapterError
from core.ai.models import AIModelRecord
from tests.fixtures.llm_runtime import LiveCatalog
from tests.fixtures.service_processes import ServiceProcesses
from tests.fixtures.shared_setup import SharedFixture, SharedSetup

type SyncCatalog = Callable[[], Awaitable[dict[str, int]]]
_COUNTS = TypeAdapter(dict[str, int])


@dataclass(frozen=True, slots=True)
class _CatalogHTTPFailure:
    status: int


_CATALOG = TypeAdapter(list[AIModelRecord] | _CatalogHTTPFailure)


def catalog_provider(provider: str) -> pytest.MarkDecorator:
    """Expose the provider to xdist before dispatch, preserving the existing test ID."""
    return pytest.mark.parametrize("provider", [pytest.param(provider, id=pytest.HIDDEN_PARAM)])


class CatalogReader(Protocol):
    async def __call__(
        self, provider: str, *, setup: SharedSetup = ..., load: LiveCatalog = ..., required: bool = ...,
    ) -> list[AIModelRecord]: ...


@pytest.fixture
def discover_live_catalog(shared_setup: SharedSetup) -> CatalogReader:
    """One real discovery per provider, independent records and failure policy per reader."""
    from tests.core.clients.live_llm_provider_helpers import (
        configured_provider,
        skip_catalog_http_error,
    )
    from tests.fixtures.llm_runtime import make_test_llm_models_service

    async def fetch(provider: str) -> list[AIModelRecord]:
        return await make_test_llm_models_service().discover_model_records_by_provider(provider)

    async def discover(
        provider: str, *, setup: SharedSetup = shared_setup, load: LiveCatalog = fetch, required: bool = False,
    ) -> list[AIModelRecord]:
        if load is fetch:
            _ = configured_provider(provider)

        async def publish() -> str:
            try:
                records = await load(provider)
            except AIProviderAdapterError as exc:
                if exc.status_code is None:
                    raise
                return _CATALOG.dump_json(_CatalogHTTPFailure(exc.status_code)).decode()
            return _CATALOG.dump_json(records).decode()

        snapshot = await setup.catalog(SharedFixture.discover_live_catalog, publish, provider=provider)
        outcome = _CATALOG.validate_json(snapshot, strict=True)
        if isinstance(outcome, _CatalogHTTPFailure):
            error = AIProviderAdapterError(f"{provider} catalog: HTTP {outcome.status}", status_code=outcome.status)
            if not required:
                skip_catalog_http_error(provider, error)
            raise error
        return outcome

    return discover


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
