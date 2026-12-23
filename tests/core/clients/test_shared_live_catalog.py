"""Provider discovery has one owner and an identical outcome for all readers."""

import asyncio
from pathlib import Path

import pytest

from core.ai.adapters.catalog_base import AIProviderAdapterError
from core.ai.models import AIModelRecord
from core.ai.providers import AICapability
from tests.core.clients.live_llm_provider_helpers import shared_live_catalog
from tests.fixtures.shared_setup import SharedSetup


async def test_catalog_skip_reaches_all_readers(tmp_path: Path) -> None:
    calls: list[str] = []

    async def load(provider: str) -> list[AIModelRecord]:
        calls.append(provider)
        await asyncio.sleep(0)
        if provider == "mistral":
            raise AIProviderAdapterError("upstream", status_code=502)
        return [AIModelRecord(provider=provider, model_id="example", capabilities=(AICapability.LLM_CHAT,))]

    async def read() -> None:
        with pytest.raises(pytest.skip.Exception, match=r"mistral: catalog temporarily unavailable \(502\)"):
            _ = await shared_live_catalog("mistral", SharedSetup(tmp_path), load)

    _ = await asyncio.gather(*(read() for _ in range(4)))
    await read()
    first = await shared_live_catalog("openrouter", SharedSetup(tmp_path), load)
    second = await shared_live_catalog("openrouter", SharedSetup(tmp_path), load)
    assert first == second and first[0] is not second[0]
    assert calls == ["mistral", "openrouter"]


async def test_catalog_failure_does_not_publish_models(tmp_path: Path) -> None:
    async def invalid(provider: str) -> list[AIModelRecord]:
        raise AIProviderAdapterError(f"{provider}: invalid catalog")

    with pytest.raises(AIProviderAdapterError, match="invalid catalog"):
        _ = await shared_live_catalog("openrouter", SharedSetup(tmp_path), invalid)
    with pytest.raises(RuntimeError, match="provider-catalog did not complete"):
        _ = await shared_live_catalog("openrouter", SharedSetup(tmp_path), invalid)
