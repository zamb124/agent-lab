"""Controlled allocation failures in the actual worker, with generation checks in PostgreSQL."""

import asyncio
import threading
import time
from uuid import uuid4

import pytest
from pydantic import SecretStr

from apps.inference.scheduler import Overloaded
from core.ai.inference_contracts import Intent, Permit
from core.config.models import InferenceInfraConfig
from core.models.inference_model import InferenceModel

pytestmark = pytest.mark.inference_cpu


def _permit(row: InferenceModel, *, warmup: bool = False) -> Permit:
    assert row.generation and row.artifact_revision
    expiry = int(time.time()) + 30
    intent = Intent(
        exp=expiry, audience="router.inference", attempt=uuid4().hex, digest="0" * 64,
        purpose="warmup" if warmup else "execute", method="embeddings", model=row.api_model_id,
        company="tenant", principal="worker", units=1,
    )
    return Permit(
        exp=expiry, intent=intent, audience="inference.execute", generation=row.generation, revision=row.artifact_revision,
    )


@pytest.mark.parametrize("batch", [False, True])
async def test_oom_stops_only_failed_generation_and_survives_cancel(
    batch: bool, unique_id: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    import torch

    from apps.inference.embedding.engines import LocalEmbeddingEngine
    from apps.inference.model_ops import report_memory_failures
    from apps.inference.runtime import Runtime

    runtime = Runtime(
        InferenceInfraConfig(backend="placeholder", accelerator="cpu"),
        replica_token=SecretStr("test"),
    )
    row = InferenceModel(
        model_id=uuid4().hex, kind="embedding", api_model_id=f"oom-{unique_id}", hf_model_id="test/shared",
        params={"dimension": 24}, artifact_revision="test", generation=uuid4().hex,
        status="ready", ready_until=InferenceModel.deadline(),
    )
    other = row.model_copy(update={"api_model_id": "unaffected", "generation": uuid4().hex})
    assert row.generation
    binding = (row.api_model_id, row.generation)
    for profile in [row, other]:
        _ = runtime.execute(
            _permit(profile, warmup=True), profile.to_entry(), {"model": profile.api_model_id, "input": "warm"}, b"",
        )
    assert len(runtime.residents) == 1
    assert await InferenceModel.set(row)
    started = threading.Event()
    release = threading.Event()
    calls: list[list[str]] = []
    original = LocalEmbeddingEngine.embed

    def fail(engine: LocalEmbeddingEngine, model: str, texts: list[str]):
        if model == row.api_model_id:
            calls.append(texts)
            started.set()
            assert release.wait(5)
            raise torch.OutOfMemoryError("simulated allocation failure")
        return original(engine, model, texts)

    monkeypatch.setattr(LocalEmbeddingEngine, "embed", fail)

    async def submit(profile: InferenceModel, text: str):
        return await runtime.submit(_permit(profile), profile.to_entry(), {"model": profile.api_model_id, "input": text}, b"")

    tasks = [asyncio.create_task(submit(row, text)) for text in (["one", "two"] if batch else ["one"])]
    await asyncio.sleep(0)
    try:
        async with runtime.serving():
            try:
                assert await asyncio.to_thread(started.wait, 3)
                if not batch:
                    _ = tasks[0].cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await tasks[0]
                release.set()
                if batch:
                    for task in tasks:
                        with pytest.raises(Overloaded):
                            await task
                assert (await submit(other, "healthy")).status_code == 200
                assert binding not in runtime.profiles and binding in runtime.memory_failures
                assert len(runtime.residents) == len(runtime.profiles) == 1
                with pytest.raises(Overloaded):
                    _ = await submit(row, "late")
                assert calls == [["one", "two"] if batch else ["one"]]

                if batch:
                    row.generation = uuid4().hex
                    assert await InferenceModel.set(row)
                await report_memory_failures(runtime)
                assert not runtime.memory_failures
                await InferenceModel.renew([binding[1]])
                current = await InferenceModel.require(row.model_id)
                if batch:
                    assert current.routable and current.generation == row.generation
                else:
                    assert current.status == "failed" and current.ready_until is None
                    assert current.error == "memory_exhausted"
                    assert not await InferenceModel.fail_placement(*binding, "memory_exhausted")
                    assert (await current.request_status("pending")).status == "pending"
            finally:
                release.set()
        assert not runtime.residents and not runtime.profiles
    finally:
        _ = await row.delete()
