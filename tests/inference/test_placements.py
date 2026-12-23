"""Live test stack. Exercise catalog, admission, publication and deletion with CPU fixtures."""

import asyncio

import httpx2
import pytest

from core.ai.inference import invoke
from core.config.models import InferenceTextModelEntry
from core.models.inference_model import InferenceModel
from tests.fixtures.services import LiveStack


async def test_private_process_routes(live_stack: LiveStack) -> None:
    """Only Router grants reach model operations. Platform commands belong to their owners."""
    async with httpx2.AsyncClient(base_url=live_stack.http("inference"), trust_env=False, timeout=5) as client:
        assert (await client.get("/health")).status_code == 200
        for path in ("/docs", "/openapi.json", "/redoc", "/inference/api/internal/debug/memory"):
            assert (await client.get(path)).status_code == 404, path
        for path in ("/inference/api/internal/realtime/command", "/inference/api/internal/debug/memory/trace"):
            assert (await client.post(path)).status_code == 404, path
        assert (await client.post("/v1/models", json={})).status_code == 403


async def _wait(row: InferenceModel, status: str, generation: str | None = None) -> InferenceModel:
    async with asyncio.timeout(30):
        while True:
            current = await InferenceModel.require(row.model_id)
            assert current.status != "failed", current.error
            assert current.candidate_status != "failed", current.candidate_error
            if current.status == status and (generation is None or current.generation == generation):
                return current
            await asyncio.sleep(0.25)


@pytest.mark.timeout(100)
async def test_publish_swap_restore_and_drain(inference_service, unique_id):
    name = "test-rerank-" + unique_id
    entry = InferenceTextModelEntry(api_model_id=name, hf_model_id="fixture/first")
    row = await InferenceModel.create_or_replace(kind="rerank", entry=entry)
    try:
        live = await _wait(row, "ready")
        assert live.generation
        catalog = await invoke("models", {"model": "catalog"}, timeout=10, purpose="discovery")
        assert catalog.status_code == 200
        assert name in {model["id"] for model in catalog.json()["data"]}
        staged = await live.stage(live.generation, entry.model_copy(update={"hf_model_id": "fixture/second"}))
        assert staged.generation == live.generation
        changed = await _wait(row, "ready", staged.candidate_id)
        assert changed.hf_model_id == "fixture/second" and changed.generation != live.generation
        assert changed.generation
        restored = await changed.stage(changed.generation, None)
        current = await _wait(row, "ready", restored.candidate_id)
        assert current.profile() == live.profile()
        await current.request_status("deleting")
        await _wait(row, "deleted")
        catalog = await invoke("models", {"model": "catalog"}, timeout=10, purpose="discovery")
        assert name not in {model["id"] for model in catalog.json()["data"]}
    finally:
        await row.delete()
