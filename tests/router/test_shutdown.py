"""SIGTERM waits for receipt ownership even when the caller has already left."""

import asyncio
from pathlib import Path

import httpx2
import pytest
from aiohttp import web

from core.types import parse_json_object
from tests.fixtures.aiohttp_ephemeral import ephemeral_web_server
from tests.fixtures.test_database_env import TEST_ROUTER_CONTROL_TOKEN
from tests.router.client import Router, running_router, sdk
from tests.router.load_probe import router_metrics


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
        async def stream_reply(request: web.Request) -> web.StreamResponse:
            assert "x-linnex-service" not in request.headers
            reply = await upstream.post(
                origin + request.path, content=await request.read(),
                headers={"authorization": request.headers["authorization"], "content-type": "application/json"},
            )
            first, separator, rest = reply.content.partition(b"\r\n\r\n")
            assert separator and b"[DONE]" in rest
            stream = web.StreamResponse(headers={"content-type": "text/event-stream"})
            _ = await stream.prepare(request)
            await stream.write(first + separator)
            _ = await release.wait()
            await stream.write(rest)
            return stream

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
        _ = app.router.add_post("/v1/chat/completions", stream_reply)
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
