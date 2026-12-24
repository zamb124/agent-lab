"""Provider discovery has one owner and an identical outcome for all readers."""

import asyncio
from pathlib import Path

import pytest

from core.ai.adapters.catalog_base import AIProviderAdapterError
from core.ai.models import AIModelRecord
from core.ai.providers import AICapability
from tests.fixtures.live_catalog import CatalogReader
from tests.fixtures.shared_setup import SharedSetup


async def test_catalog_skip_reaches_all_readers(tmp_path: Path, discover_live_catalog: CatalogReader) -> None:
    calls: list[str] = []

    async def load(provider: str) -> list[AIModelRecord]:
        calls.append(provider)
        await asyncio.sleep(0)
        if provider == "mistral":
            raise AIProviderAdapterError("upstream", status_code=502)
        return [AIModelRecord(provider=provider, model_id="example", capabilities=(AICapability.LLM_CHAT,))]

    async def read() -> None:
        with pytest.raises(pytest.skip.Exception, match=r"mistral: catalog temporarily unavailable \(502\)"):
            _ = await discover_live_catalog("mistral", setup=SharedSetup(tmp_path), load=load)

    _ = await asyncio.gather(*(read() for _ in range(4)))
    await read()
    with pytest.raises(AIProviderAdapterError) as failure:
        _ = await discover_live_catalog("mistral", setup=SharedSetup(tmp_path), load=load, required=True)
    assert failure.value.status_code == 502
    first = await discover_live_catalog("openrouter", setup=SharedSetup(tmp_path), load=load)
    second = await discover_live_catalog("openrouter", setup=SharedSetup(tmp_path), load=load)
    assert first == second and first[0] is not second[0]
    assert calls == ["mistral", "openrouter"]


async def test_catalog_failure_does_not_publish_models(tmp_path: Path, discover_live_catalog: CatalogReader) -> None:
    async def invalid(provider: str) -> list[AIModelRecord]:
        raise AIProviderAdapterError(f"{provider}: invalid catalog")

    with pytest.raises(AIProviderAdapterError, match="openrouter: invalid catalog"):
        _ = await discover_live_catalog("openrouter", setup=SharedSetup(tmp_path), load=invalid)
    with pytest.raises(RuntimeError, match="provider-catalog did not complete"):
        _ = await discover_live_catalog("openrouter", setup=SharedSetup(tmp_path), load=invalid)
