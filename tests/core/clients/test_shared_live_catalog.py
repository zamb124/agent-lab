"""Provider discovery has one owner and an identical outcome for all readers."""

import asyncio
from pathlib import Path

import pytest

from core.ai.adapters.catalog_base import AIProviderAdapterError
from core.ai.models import AIModelRecord
from core.ai.providers import AICapability
from tests.core.clients.live_llm_provider_helpers import LiveCatalog
from tests.fixtures.shared_setup import SharedSetup


@pytest.fixture
def shared_setup(tmp_path: Path) -> SharedSetup:
    """Never publish probe data to the live provider directory."""
    return SharedSetup(tmp_path)


@pytest.fixture
def catalog_calls() -> list[str]:
    return []


@pytest.fixture
def catalog_source(catalog_calls: list[str]) -> LiveCatalog:
    async def load(provider: str) -> list[AIModelRecord]:
        catalog_calls.append(provider)
        await asyncio.sleep(0)
        if provider == "mistral":
            raise AIProviderAdapterError("upstream", status_code=502)
        return [AIModelRecord(provider=provider, model_id="example", capabilities=(AICapability.LLM_CHAT,))]

    return load


async def test_catalog_skip_reaches_all_readers(discover_live_catalog: LiveCatalog, catalog_calls: list[str]) -> None:
    async def read() -> None:
        with pytest.raises(pytest.skip.Exception, match=r"mistral: catalog temporarily unavailable \(502\)"):
            _ = await discover_live_catalog("mistral")

    _ = await asyncio.gather(*(read() for _ in range(4)))
    await read()
    first = await discover_live_catalog("openrouter")
    second = await discover_live_catalog("openrouter")
    assert first == second and first[0] is not second[0]
    assert catalog_calls == ["mistral", "openrouter"]


async def invalid_catalog(provider: str) -> list[AIModelRecord]:
    raise AIProviderAdapterError(f"{provider}: invalid catalog")


@pytest.mark.parametrize("catalog_source", [invalid_catalog])
async def test_catalog_failure_does_not_publish_models(discover_live_catalog: LiveCatalog) -> None:
    with pytest.raises(AIProviderAdapterError, match="openrouter: invalid catalog"):
        _ = await discover_live_catalog("openrouter")
    with pytest.raises(RuntimeError, match="provider-catalog did not complete"):
        _ = await discover_live_catalog("openrouter")
