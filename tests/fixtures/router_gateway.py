"""Compiled Router and application control plane shared by transport and consumer tests."""

import asyncio
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from core.ai.router_access import RouterApplicationAccess
from core.ai.router_control import RouterControl
from core.ai.router_routes import RouterDeployment
from core.api.router_control import RouterControlHttp
from core.authz import AuthzService
from core.clients.redis_client import RedisClient
from core.config import BaseSettings, ProxyConfig, get_settings
from core.config.models import LLMConfig
from core.http.egress_route_preference import EgressRoutePreference
from core.http.proxy_pool import ProxyPool
from core.http.router_egress import RouterEgress
from scripts.dev.run import ROUTER_EXECUTABLE, router_binary
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.router_billing import AGE, service
from tests.fixtures.shared_setup import SharedFixture, SharedSetup
from tests.router.client import SERVICE_TOKEN, running_router


@pytest.fixture(scope="session")
async def router_executable(shared_setup: SharedSetup) -> Path:
    async def build() -> None:
        _ = await asyncio.to_thread(router_binary)

    await shared_setup.once(SharedFixture.router_executable, build)
    return ROUTER_EXECUTABLE


@pytest.fixture
def control(platform_redis_client: RedisClient) -> RouterControl:
    preference = EgressRoutePreference(platform_redis_client, ProxyConfig())
    return RouterControl(service(), RouterEgress(uuid4().hex, ProxyPool(), preference), max_rate_age=AGE)


@pytest.fixture
async def catalog_router(
    router_executable: Path, emulator_server: EmulatorServer, authz_service: AuthzService,
    control: RouterControl, monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[BaseSettings]:
    """No replica, no external credentials. Tests supply provider configuration to control."""
    settings = get_settings()
    isolated = settings.model_copy(update={"llm": LLMConfig()})
    deployment = RouterDeployment(service_token=SecretStr(SERVICE_TOKEN), network="test", inference_project="inference")
    access = RouterApplicationAccess(authz_service, control, deployment, isolated.llm, ProxyConfig(enabled=False))
    async with serve_router_control(router_executable, emulator_server, access) as url:
        monkeypatch.setattr(settings.server, "router_service_url", url.removesuffix("/v1"))
        yield isolated


@asynccontextmanager
async def serve_router_control(
    router_executable: Path, emulator_server: EmulatorServer, access: RouterApplicationAccess,
) -> AsyncGenerator[str]:
    """Run the compiled Router against this test's control plane."""
    app = FastAPI()
    app.add_api_route("/control/{action}", RouterControlHttp(access).handle, methods=["POST"])
    with emulator_server.serve(app) as origin:
        async with running_router(router_executable, origin + "/control") as (url, _):
            yield url
