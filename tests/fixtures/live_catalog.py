"""Share a loopback Router catalog once per test database."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Protocol

import pytest
from pydantic import TypeAdapter

from core.ai.adapters.catalog_base import AIProviderAdapterError
from core.ai.llm_models_service import LLMModelsService
from core.ai.models import AIModelRecord
from core.config import BaseSettings
from tests.fixtures.llm_runtime import LiveCatalog
from tests.fixtures.provider_emulator import local_providers as local_providers
from tests.fixtures.router_gateway import catalog_router as catalog_router
from tests.fixtures.router_gateway import control as control
from tests.fixtures.router_gateway import router_executable as router_executable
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
def discover_live_catalog(shared_setup: SharedSetup, local_providers: LLMModelsService) -> CatalogReader:
    """One local discovery per provider, independent records and failure policy per reader."""
    from tests.core.clients.live_llm_provider_helpers import (
        configured_provider,
        skip_catalog_http_error,
    )

    async def fetch(provider: str) -> list[AIModelRecord]:
        return await local_providers.discover_model_records_by_provider(provider)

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
            if load is not fetch and not required:
                skip_catalog_http_error(provider, error)
            raise error
        return outcome

    return discover


@pytest.fixture
def synced_live_catalog(
    shared_setup: SharedSetup, local_providers: LLMModelsService, catalog_router: BaseSettings,
) -> SyncCatalog:
    """Only the elected publisher writes the local catalog."""
    # Limit writes to these upsert-only catalogs. Authoritative sync could remove another test's rows.
    catalog_router.proxy.router.providers = {"openai": "direct", "bothub": "direct", "openrouter": "direct"}

    async def publish() -> str:
        counts = await local_providers.sync_all_providers()
        assert isinstance(counts, dict)
        assert sum(counts.values()) > 0, "No model catalog available through Router"
        return _COUNTS.dump_json(counts).decode()

    async def read() -> dict[str, int]:
        snapshot = await shared_setup.catalog(SharedFixture.synced_live_catalog, publish)
        return _COUNTS.validate_json(snapshot, strict=True)

    return read
