"""Capture a real chat catalog once and exercise both installed apps against the same projection."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from hashlib import sha256
from pathlib import Path

from pydantic import TypeAdapter

from core.ai.adapters.model_catalog import create_model_catalog_adapter_registry
from core.ai.models import AIModelRecord
from core.ai.providers import AICapability, platform_provider_specs_for_capability
from core.config import get_settings
from core.config.llm_openai_compat import llm_provider_block

type Catalog = list[tuple[str, str]]
_catalog = TypeAdapter(Catalog)


def fingerprint(models: Catalog) -> str:
    return sha256(_catalog.dump_json(models)).hexdigest()


async def capture(path: Path, providers: list[str]) -> None:
    """Discovery only. Do not send prompts, probe embeddings or persist provider payloads."""
    registry = create_model_catalog_adapter_registry(get_settings())
    supported = {spec.provider for spec in platform_provider_specs_for_capability(AICapability.LLM_CHAT)}
    if not providers or len(set(providers)) != len(providers) or not supported.issuperset(providers):
        raise ValueError("Specify distinct chat providers")

    async def discover(provider: str) -> Catalog:
        adapter = registry.get(provider)
        if not adapter.is_configured():
            raise ValueError(f"Provider is not configured: {provider}")
        records = await adapter.list_models(probe_embeddings=False)
        pairs = [(row.provider, row.model_id) for row in records if AICapability.LLM_CHAT in row.capabilities]
        if not pairs or any(key != provider for key, _ in pairs):
            raise ValueError(f"Missing or inconsistent chat catalog: {provider}")
        return pairs

    groups = await asyncio.gather(*(discover(provider) for provider in providers))
    models = sorted(pair for group in groups for pair in group)
    if len(models) != len(set(models)):
        raise ValueError("Duplicate provider/model")
    with path.open("xb") as output:
        _ = output.write(_catalog.dump_json(models))
    print(json.dumps({"providers": len(providers), "models": len(models), "sha256": fingerprint(models)}))


@asynccontextmanager
async def catalog_entry() -> AsyncGenerator[Catalog | None]:
    """Insert the selected chat IDs only on a test stack. Never replace a synced catalog."""
    source = os.environ.get("LINNEX_SIM_CATALOG")
    provider = os.environ.get("LINNEX_SIM_MODEL_PROVIDER")
    if source and provider:
        raise ValueError("Choose a snapshot or a single configured provider")
    if source:
        models = _catalog.validate_json(Path(source).read_bytes(), strict=True)
        assert models and models == sorted(set(models)) and all(p and m for p, m in models)
        assert not await AIModelRecord.objects.count(), "A snapshot requires an empty test catalog"
    elif provider:
        config = llm_provider_block(get_settings().llm, provider)
        assert config and config.smoke_model
        if await AIModelRecord.by_provider_and_model_id(provider, config.smoke_model) is not None:
            yield None
            return
        models = [(provider, config.smoke_model)]
    else:
        yield None
        return
    records = [AIModelRecord(provider=p, model_id=m, capabilities=(AICapability.LLM_CHAT,)) for p, m in models]
    ids = [row.ai_model_id for row in records]
    assert len(ids) == len(set(ids))
    _ = await AIModelRecord.objects.bulk_create(records, batch_size=len(records))
    try:
        yield models if source else None
    finally:
        removed = await AIModelRecord.objects.filter(ai_model_id__in=ids).delete()
        assert removed == len(records)


if __name__ == "__main__":
    from scripts.testing.stack import bootstrap_test_environment

    bootstrap_test_environment()
    asyncio.run(capture(Path(sys.argv[1]), sys.argv[2:]))
