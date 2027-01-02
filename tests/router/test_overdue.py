"""A loss after the provider has received the POST must leave one discoverable liability."""

import asyncio
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI, Request
from httpx2 import AsyncClient, TransportError

from apps.frontend.di import FrontendDi
from core.ai.router_control import RouterControl
from core.models.identity_models import Company
from core.models.router_operation import RouterOperation
from core.types import JsonObject
from core.utils.time import utcnow
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.router_identity import active_router_key
from tests.router.client import published_identity, running_router
from tests.router.egress import setup_proxy
from tests.router.linux import kill_router
from tests.router.load_probe import router_metrics

pytestmark = pytest.mark.usefixtures("openai_chat_deployment")


@pytest.mark.parametrize(("minutes", "stage"), [(11, 1), (36, 2)])
async def test_killed_after_post_never_resends_or_spends(
    frontend_client: AsyncClient, auth_headers: dict[str, str], frontend_di: FrontendDi,
    control: RouterControl, publication_release: str, router_executable: Path, receipt_dsn: str,
    emulator_server: EmulatorServer, minutes: int, stage: int,
) -> None:
    provider = FastAPI()
    sent: list[bytes] = []
    accepted = asyncio.Event()
    release = asyncio.Event()

    @provider.post("/v1/chat/completions")
    async def stalled(request: Request) -> JsonObject:
        sent.append(await request.body())
        accepted.set()
        _ = await asyncio.wait_for(release.wait(), 15)
        return {"error": "connection already gone"}

    with emulator_server.serve(provider) as origin:
        access, secret = await setup_proxy(
            frontend_client, auth_headers, frontend_di, control, "managed", ["http://127.0.0.1:1"],
            endpoint=origin + "/v1", provider_policy="direct_then_proxy",
        )
        key = await active_router_key(secret)
        assert key
        tenant = key.company_id
        before = await Company.get(tenant)
        assert before
        access.catalog_revision = publication_release
        env, access.publisher = published_identity(publication_release)
        await access.publish_catalog(key.key_id)
        headers = {"authorization": f"Bearer {secret}", "idempotency-key": "lost-after-send"}
        payload = {"model": "test/chat", "messages": [{"role": "user", "content": "one question"}]}

        def replica():
            return running_router(router_executable, None, identity=env, receipt_dsn=receipt_dsn, isolate_to=origin)

        async with AsyncClient(trust_env=False, timeout=20) as client:
            async with replica() as (url, process):
                job = asyncio.create_task(client.post(url + "/chat/completions", headers=headers, json=payload))
                try:
                    async with asyncio.timeout(10):
                        while not accepted.is_set():
                            if job.done():
                                pytest.fail(f"No dispatch: {job.result().status_code}")
                            await asyncio.sleep(0.02)
                    op, = await RouterOperation.objects.filter(company_id=tenant).all()
                    assert op.held_rub == 1 and op.state == "admitted"
                    assert len(sent) == 1 and b"one question" in sent[0]
                    await kill_router(process)
                    with pytest.raises(TransportError):
                        _ = await job
                finally:
                    release.set()
                    if not job.done():
                        _ = job.cancel()
                        _ = await asyncio.gather(job, return_exceptions=True)

            _ = await RouterOperation.objects.filter(operation_id=op.operation_id).update(
                created_at=utcnow() - timedelta(minutes=minutes),
            )
            async with replica() as (a, _), replica() as (b, _), asyncio.timeout(10):
                for base in (a, b):
                    while True:
                        metrics = await client.get(base.removesuffix("/v1") + "/metrics")
                        if router_metrics(metrics.text)["router_review_waiting"] == "1":
                            break
                        await asyncio.sleep(0.05)
                    duplicate = await client.post(base + "/chat/completions", headers=headers, json=payload)
                    assert duplicate.status_code == 409
                current, = await RouterOperation.objects.filter(company_id=tenant).all()
                assert current.operation_id == op.operation_id and current.review_stage == stage
                assert current.state == "reconciliation" and current.held_rub == 1
                assert current.receipt is None and current.pending_receipt is None
                assert current.charged_rub is None and current.usage_id is None and len(sent) == 1
                after = await Company.get(tenant)
                assert after and (after.balance, after.balance_version) == (before.balance, before.balance_version)
                assert await RouterOperation.claim_review_delivery_by_retry_at_asc(tenant) == [op.operation_id]
                assert not await RouterOperation.claim_review_delivery_by_retry_at_asc(tenant)
