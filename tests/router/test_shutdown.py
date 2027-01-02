"""SIGTERM waits for receipt ownership even when the caller has already left."""

import asyncio
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import httpx2
import pytest
from aiohttp import web

from apps.frontend.di import FrontendDi
from core.ai.router_control import RouterControl
from core.models.billing_resource_price import BillingResourcePrice
from core.models.identity_models import Company
from core.models.router_operation import RouterOperation
from core.types import parse_json_object
from tests.fixtures.aiohttp_ephemeral import ephemeral_web_server
from tests.fixtures.auth import Principal
from tests.fixtures.test_database_env import TEST_ROUTER_CONTROL_TOKEN
from tests.router.application import publish_application
from tests.router.client import (
    Router,
    published_identity,
    running_router,
    sdk,
    wait_publication_ready,
)
from tests.router.linux import kill_router
from tests.router.load_probe import router_metrics
from tests.router.provider_events import install_paused_stream


@pytest.mark.parametrize("stage", ["admit", "stream", "finish", "disconnect"])
async def test_sigterm_keeps_exactly_one_inflight_receipt(
    router_executable: Path, router_control_url: Router, stage: str,
) -> None:
    origin, sends, receipts = router_control_url
    waiting = asyncio.Event()
    release = asyncio.Event()
    calls: list[str] = []
    stopping_at = "/admit" if stage == "admit" else "/finish"

    async with httpx2.AsyncClient(trust_env=False, timeout=8) as upstream:
        async def hold(request: web.Request) -> web.Response:
            assert request.headers["x-linnex-service"] == TEST_ROUTER_CONTROL_TOKEN
            if request.path == "/ready":
                return web.json_response({"ready": True})
            calls.append(request.path)
            headers = {"x-linnex-service": TEST_ROUTER_CONTROL_TOKEN, "content-type": "application/json"}
            if "authorization" in request.headers:
                headers["authorization"] = request.headers["authorization"]
            body = await request.read()
            if stage != "stream" and request.path == stopping_at:
                waiting.set()
                _ = await release.wait()
            response = await upstream.post(origin + request.path, content=body, headers=headers)
            if stage == "stream" and request.path == "/admit":
                grant = parse_json_object(response.content, "grant")
                grant["endpoint"] = endpoint + "/v1"
                return web.json_response(grant)
            return web.Response(body=response.content, status=response.status_code, content_type="application/json")

        app = web.Application()
        _ = app.router.add_post("/{method}", hold)
        install_paused_stream(app, upstream, origin, release)
        async with (
            ephemeral_web_server(app) as endpoint,
            running_router(router_executable, endpoint) as (url, process),
            httpx2.AsyncClient(base_url=url.removesuffix("/v1"), trust_env=False) as probe,
            sdk(url, "managed") as client,
        ):
            async def submit() -> None:
                if stage == "stream":
                    async with await client.chat.completions.create(
                        model="test/chat", messages=[{"role": "user", "content": "example"}], stream=True,
                    ) as stream:
                        assert (await anext(stream)).choices[0].delta.content == "ok"
                        waiting.set()
                        chunks = [item async for item in stream]
                    assert any(choice.finish_reason == "stop" for chunk in chunks for choice in chunk.choices)
                    assert chunks[-1].usage and chunks[-1].usage.total_tokens == 105
                elif stage == "disconnect":
                    async with await client.chat.completions.create(
                        model="test/chat", messages=[{"role": "user", "content": "cancel"}], stream=True,
                    ) as stream:
                        assert (await anext(stream)).choices[0].delta.content == "partial"
                else:
                    reply = await client.chat.completions.create(
                        model="test/chat", messages=[{"role": "user", "content": "example"}],
                    )
                    assert reply.choices[0].message.content == "ok"

            assert (await probe.get("/ready")).status_code == 200
            async with asyncio.TaskGroup() as group:
                caller = group.create_task(submit())
                try:
                    _ = await asyncio.wait_for(waiting.wait(), timeout=6)
                    if stage == "disconnect":
                        await caller
                    process.terminate()
                    async with asyncio.timeout(3):
                        while (await probe.get("/ready")).status_code == 200:
                            await asyncio.sleep(0.01)
                    assert (await probe.get("/health")).status_code == 200
                    assert (await probe.get("/ready")).status_code == 503
                    assert (await probe.get("/ready/inference")).status_code == 503
                    blocked = await probe.post("/v1/chat/completions", json={}, headers={"accept-language": "ru"})
                    assert blocked.status_code == 503
                    assert blocked.headers["content-language"] == "ru"
                    assert b"router_draining" in blocked.content
                    assert (await probe.get("/v1/models")).status_code == 503
                    assert (await probe.post("/internal/inference/v1/embeddings")).status_code == 503
                    samples = router_metrics((await probe.get("/metrics")).text)
                    assert int(samples["router_active_operations"]) == int(stage != "admit")
                    assert not receipts
                    assert process.returncode is None
                finally:
                    release.set()
            assert await asyncio.wait_for(process.wait(), timeout=5) == 0
            assert calls == ["/admit", "/finish"]
            assert sends == ["Bearer provider-key"]
            receipt, = receipts
            assert receipt["outcome"] == ("unknown" if stage == "disconnect" else "completed")


@pytest.mark.usefixtures("openai_chat_deployment")
@pytest.mark.parametrize("transition", ["upgrade", "rollback", "kill"])
async def test_release_change_during_paid_stream(
    frontend_client: httpx2.AsyncClient, auth_principal: Principal, frontend_di: FrontendDi, control: RouterControl,
    publication_release: str, router_control_url: Router, router_executable: Path,
    receipt_dsn: str, monkeypatch: pytest.MonkeyPatch, transition: str,
) -> None:
    """Replace the reader, publication key and price while the original request is still in flight."""
    origin, sends, _ = router_control_url
    release = asyncio.Event()
    app = web.Application()
    async with httpx2.AsyncClient(trust_env=False, timeout=30) as http:
        install_paused_stream(app, http, origin, release)
        async with ephemeral_web_server(app) as upstream:
            access, key, secret = await publish_application(
                auth_principal, frontend_di, control, upstream, "managed", publication_release, frontend_client, monkeypatch,
            )
            before = await Company.get(key.company_id)
            assert before
            activity = RouterOperation.objects.filter(principal_id=key.key_id)
            first, access.publisher = published_identity(publication_release)
            await access.publish_catalog(key.key_id)
            headers = {"Authorization": f"Bearer {secret}", "Idempotency-Key": "active-stream"}
            body = {
                "model": "test/chat", "messages": [{"role": "user", "content": "token-price"}],
                "stream": True, "stream_options": {"include_usage": True},
            }
            async with (
                running_router(
                    router_executable, None, identity=first, receipt_dsn=receipt_dsn, isolate_to=upstream,
                    previous_image=transition == "upgrade",
                ) as (source, process),
                http.stream("POST", source + "/chat/completions", headers=headers, json=body) as stream,
            ):
                try:
                    assert stream.status_code == 200
                    frames = stream.aiter_lines()
                    first_frame = await anext(frames)
                    assert first_frame.startswith("data:") and '"ok"' in first_frame
                    [pending] = await activity.all()
                    assert pending.state == "admitted" and pending.held_rub == 1
                    await BillingResourcePrice.replace_catalog(key.company_id, {"llm": {"*": 0.002}})
                    access.catalog_revision = uuid4().hex
                    second, access.publisher = published_identity(access.catalog_revision)
                    await access.publish_catalog(key.key_id)
                    async with running_router(
                        router_executable, None, identity=second, receipt_dsn=receipt_dsn, isolate_to=upstream,
                        previous_image=transition == "rollback",
                    ) as (receiver, _):
                        await wait_publication_ready(http, receiver, "applications")
                        target = receiver + "/chat/completions"
                        assert (await http.post(target, headers=headers, json=body)).status_code == 409
                        assert sends == ["Bearer provider-key"]
                        if transition == "kill":
                            await kill_router(process)
                            with pytest.raises(httpx2.TransportError):
                                _ = [line async for line in frames]
                            release.set()
                            [unresolved] = await activity.all()
                            assert unresolved.operation_id == pending.operation_id
                            assert unresolved.state == "admitted" and unresolved.held_rub == 1
                            assert unresolved.receipt is None and unresolved.pending_receipt is None
                            assert unresolved.usage_id is None and unresolved.charged_rub is None
                            unchanged = await Company.get(key.company_id)
                            assert unchanged and unchanged.balance_version == before.balance_version
                            assert unchanged.balance == before.balance and len(sends) == 1
                            assert (await http.post(target, headers=headers, json=body)).status_code == 409
                            assert len(sends) == 1
                            return
                        release.set()
                        tail = [line async for line in frames if line]
                        assert tail[-1] == "data: [DONE]"
                        assert any('"total_tokens"' in line and "105" in line for line in tail)
                        assert (await http.post(target, headers=headers, json=body)).status_code == 409
                        headers["Idempotency-Key"] = "next-stream"
                        response = await http.post(target, headers=headers, json=body)
                        assert response.status_code == 200 and response.text.rstrip().endswith("data: [DONE]")
                finally:
                    release.set()
            assert sends == ["Bearer provider-key"] * 2
            rows = await activity.all()
            assert len(rows) == 2 and len({row.usage_id for row in rows}) == 2
            for row in rows:
                assert row.state == "settled" and row.receipt and row.usage_id and row.held_rub == 0
                expected = "0.105" if row.operation_id == pending.operation_id else "0.210"
                assert row.charged_rub == Decimal(expected)
            after = await Company.get(key.company_id)
            assert after and after.balance_version == before.balance_version + 2
            assert after.balance == before.balance - Decimal("0.315")
