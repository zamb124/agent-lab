"""One origin for Frontend, Flows, Sync and realtime in browser and native acceptance tests."""

import asyncio
import ssl
import time
from abc import ABC, abstractmethod
from collections.abc import AsyncGenerator
from contextlib import aclosing, asynccontextmanager
from dataclasses import dataclass, field

import httpx2
from aiohttp import ClientConnectionResetError, web

from tests.ui.centrifugo_ws_proxy import relay_centrifugo
from tests.ui.e2e_worker import ui_e2e_scope_headers


@dataclass
class IngressTraffic(ABC):
    realtime_ready: asyncio.Event = field(default_factory=asyncio.Event)
    uploaded: list[str] = field(default_factory=list)
    disconnects: list[dict[str, str | int]] = field(default_factory=list)
    response_holds: dict[str, asyncio.Event] = field(default_factory=dict)

    @abstractmethod
    def observe(self, request: web.Request, flow_id: str, body: bytes) -> dict[str, str | int] | None: ...


@asynccontextmanager
async def ui_ingress(
    *, port: int, origins: set[str], frontend_port: int, flows_port: int,
    sync_port: int | None = None, tls: ssl.SSLContext | None = None, traffic: IngressTraffic | None = None, flow_id: str = "",
) -> AsyncGenerator[None]:
    scheme = "https" if tls else "http"
    # Share connections only. A client cookie jar would leak state between WebViews.
    async with httpx2.AsyncHTTPTransport(trust_env=False) as transport:
        async def forward(request: web.Request) -> web.StreamResponse:
            origin = f"{scheme}://{request.host}"
            if origin not in origins:
                raise web.HTTPForbidden()
            if request.path == "/realtime/connection/websocket":
                if request.headers.get("Origin") != origin:
                    raise web.HTTPForbidden()
                return await relay_centrifugo(request, connected=traffic.realtime_ready.set if traffic else None)
            target_port = flows_port if request.path.startswith(("/flows", "/static/flows/")) else frontend_port
            if sync_port is not None and request.path.startswith(("/sync/", "/static/sync/")):
                target_port = sync_port
            body = await request.read()
            started = time.monotonic()
            sample = traffic.observe(request, flow_id, body) if traffic else None
            headers = {k: v for k, v in request.headers.items() if k.lower() not in {"connection", "transfer-encoding", "content-length"}}
            headers.update(ui_e2e_scope_headers())
            headers["X-Forwarded-Proto"] = scheme
            outbound = httpx2.Request(
                request.method, f"http://127.0.0.1:{target_port}{request.raw_path}", headers=headers, content=body,
                extensions={"timeout": httpx2.Timeout(300, connect=30).as_dict()},
            )
            async with aclosing(await transport.handle_async_request(outbound)) as upstream:
                # Backpressure only. Preserve the actual upstream status, headers and bytes.
                if traffic and (release := traffic.response_holds.get(request.path)):
                    _ = await release.wait()
                if sample is not None:
                    sample.update(status=upstream.status_code, headers_ms=round((time.monotonic() - started) * 1000))
                if traffic and request.path.startswith("/flows/api/v1/files/uploads") and 200 <= upstream.status_code < 300:
                    traffic.uploaded.append(request.method + " " + request.path)
                response = web.StreamResponse(status=upstream.status_code)
                for name, value in upstream.headers.multi_items():
                    if name.lower() not in {"connection", "transfer-encoding", "keep-alive"}:
                        response.headers.add(name, value)
                phase = "headers"
                try:
                    _ = await response.prepare(request)
                    phase = "body"
                    async for part in upstream.aiter_raw():
                        await response.write(part)
                except ClientConnectionResetError:
                    # Do not mask transport failures or record tenant URLs, cookies or payloads.
                    if traffic is None:
                        raise
                    traffic.disconnects.append({
                        "route": sample["route"] if sample else "other", "phase": phase,
                        **{k: v for k, v in (sample or {}).items() if k in ("asset", "stage")},
                        "method": request.method, "status": upstream.status_code,
                        "elapsed_ms": round((time.monotonic() - started) * 1000),
                    })
                    raise
                if sample is not None:
                    sample["body_ms"] = round((time.monotonic() - started) * 1000)
                return response

        app = web.Application()
        _ = app.router.add_route("*", "/{tail:.*}", forward)
        runner = web.AppRunner(app)
        await runner.setup()
        try:
            await web.TCPSite(runner, "127.0.0.1", port, ssl_context=tls).start()
            yield
        finally:
            await runner.cleanup()
