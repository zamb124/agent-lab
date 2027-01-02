"""Router readiness may be delayed across a rollout. Only preflight is repeatable."""

from uuid import uuid4

import pytest
from fastapi import FastAPI, Response
from oxyde import atomic
from pydantic import SecretStr

from core.ai.inference import ROUTER_READY_DELAYS
from core.config import get_settings
from core.config.models import InferenceInfraConfig
from core.models.inference_model import InferenceModel
from core.types import JsonObject
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.test_database_env import TEST_PERMIT_PUBLIC, TEST_WARMUP_PRIVATE

pytestmark = pytest.mark.inference_cpu


@pytest.mark.timeout(100)
async def test_late_router_defers_warmup_and_publishes_once(
    emulator_server: EmulatorServer, unique_id: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from apps.inference.model_ops import prepare_placement
    from apps.inference.runtime import Runtime

    app = FastAPI()
    available = False
    checks = 0
    probes = 0
    row = InferenceModel(
        model_id=uuid4().hex, api_model_id=f"delayed-{unique_id}", hf_model_id="test/pinned",
        status="downloading", kind="embedding", generation=uuid4().hex, params={"dimension": 2},
    )
    runtime = Runtime(InferenceInfraConfig(backend="placeholder", accelerator="cpu"), permit_public_key=TEST_PERMIT_PUBLIC, warmup_key=SecretStr(TEST_WARMUP_PRIVATE), replica_token=SecretStr("test"))

    @app.get("/ready/inference")
    async def ready() -> Response:
        nonlocal checks
        checks += 1
        return Response(status_code=200 if available else 503)

    @app.post("/internal/inference/v1/embeddings")
    async def embeddings() -> JsonObject:
        nonlocal probes
        probes += 1
        return {"model": row.api_model_id, "data": [{"index": 0, "embedding": [1, 0]}]}

    # Keep the uncommitted placement private while the live stack runs its
    # own recovery and publication loop against the same database.
    async with atomic(using="shared"), runtime.serving():
        _ = await InferenceModel.set(row)
        try:
            with emulator_server.serve(app) as url:
                monkeypatch.setattr(get_settings().server, "router_service_url", url)
                # The dedicated user pool has no ready endpoints during a cold start.
                monkeypatch.setattr(get_settings().server, "router_local_url", "http://127.0.0.1:1")
                await prepare_placement(runtime, row, router_retry_delays=(0,) * len(ROUTER_READY_DELAYS))
                assert checks == 12
                deferred = await InferenceModel.require(row.model_id)
                assert deferred.status == "pending" and deferred.error == "router_unavailable"
                assert not deferred.routable and probes == 0
                assert not await row.transition("warming", "ready")
                available = True
                claimed = await InferenceModel.claim_next_pending_download_by_created_at_asc()
                assert claimed and claimed.model_id == row.model_id and claimed.generation != row.generation
                await prepare_placement(runtime, claimed)
                assert checks == 13
                current = await InferenceModel.require(row.model_id)
                assert current.routable and current.error is None and probes == 1
        finally:
            _ = await row.delete()


@pytest.mark.parametrize("cancel", [True, False])
async def test_cancelled_or_rejected_warmup_is_not_requeued(
    emulator_server: EmulatorServer, unique_id: str, monkeypatch: pytest.MonkeyPatch, cancel: bool,
) -> None:
    from apps.inference.model_ops import prepare_placement
    from apps.inference.runtime import Runtime

    app = FastAPI()
    row = InferenceModel(
        model_id=uuid4().hex, api_model_id=f"cancel-{unique_id}", hf_model_id="test/pinned",
        status="downloading", kind="rerank", generation=uuid4().hex,
    )
    runtime = Runtime(InferenceInfraConfig(backend="placeholder", accelerator="cpu"), permit_public_key=TEST_PERMIT_PUBLIC, warmup_key=SecretStr(TEST_WARMUP_PRIVATE), replica_token=SecretStr("test"))
    probes = 0

    @app.get("/ready/inference")
    async def ready() -> Response:
        if cancel:
            current = await InferenceModel.require(row.model_id)
            _ = await current.request_status("deleting")
        return Response(status_code=200)

    @app.post("/internal/inference/v1/rerank")
    async def rerank() -> Response:
        nonlocal probes
        probes += 1
        return Response(status_code=503)

    _ = await InferenceModel.set(row)
    try:
        async with runtime.serving():
            with emulator_server.serve(app) as url:
                monkeypatch.setattr(get_settings().server, "router_service_url", url)
                await prepare_placement(runtime, row)
        current = await InferenceModel.require(row.model_id)
        assert not current.routable
        if cancel:
            # The live worker may already have drained the deletion.
            assert current.status in {"deleting", "deleted"} and probes == 0
        else:
            assert current.status == "failed" and current.error == "warmup_failed" and probes == 1
    finally:
        _ = await row.delete()
