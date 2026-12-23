"""Real Router connections to loopback only. HTTP refusals are terminal for network selection."""

import asyncio
from pathlib import Path

import pytest
from fastapi import FastAPI, Response
from pydantic import SecretStr

from core.ai.inference import invoke
from core.ai.router_access import RouterApplicationAccess
from core.ai.router_control import RouterControl
from core.ai.router_routes import RouterDeployment
from core.authz import AuthzService
from core.config import ProxyConfig, get_settings
from core.config.models import LLMConfig, OpenRouterProviderConfig
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.router_gateway import serve_router_control
from tests.fixtures.test_database_env import TEST_ROUTER_CONTROL_TOKEN


async def test_catalog_uses_only_permitted_paths(
    router_executable: Path, emulator_server: EmulatorServer, control: RouterControl,
    authz_service: AuthzService, monkeypatch: pytest.MonkeyPatch, unused_tcp_port: int,
) -> None:
    deployment = RouterDeployment(
        service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", inference_project="metadata",
        provider_egress={"openrouter": "direct_then_proxy"},
    )
    access = RouterApplicationAccess(authz_service, control, deployment, LLMConfig(), ProxyConfig())
    calls: list[str] = []
    supplier = FastAPI()
    body = b'{"data":[{"id":"test"}]}'

    @supplier.get("/models")
    async def catalog() -> Response:
        calls.append("direct")
        return Response(body, status_code=status, media_type="application/json")

    async def proxy(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            _ = await reader.readuntil(b"\r\n\r\n")
            calls.append("proxy")
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n"
                         + f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()

    async def discover() -> int:
        reply = await invoke("models", {"model": "catalog"}, provider="openrouter", purpose="discovery", timeout=10)
        return reply.status_code

    async with serve_router_control(router_executable, emulator_server, access) as url, (
        await asyncio.start_server(proxy, "127.0.0.1", 0)
    ) as server:
        monkeypatch.setattr(get_settings().server, "router_service_url", url.removesuffix("/v1"))
        access.proxy = ProxyConfig(enabled=True, proxies=[f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"])
        with emulator_server.serve(supplier) as origin:
            access.llm.openrouter = OpenRouterProviderConfig(
                api_key="fixture", base_url=origin, models_url=origin + "/models",
            )
            for status in (401, 403, 429, 451, 200):
                calls.clear()
                assert await discover() == status
                assert calls == ["direct"]
            calls.clear()
            deployment.provider_egress["openrouter"] = "blocked"
            assert await discover() == 403
            assert not calls
            deployment.provider_egress["openrouter"] = "proxy"
            assert await discover() == 200
            assert calls == ["proxy"]
            calls.clear()
            access.proxy.enabled = False
            assert await discover() == 503
            assert not calls
            access.proxy.enabled = True
            deployment.provider_egress["openrouter"] = "direct_then_proxy"
            access.llm.openrouter.models_url = f"http://127.0.0.1:{unused_tcp_port}/models"
            assert await discover() == 200
            assert calls == ["proxy"]
