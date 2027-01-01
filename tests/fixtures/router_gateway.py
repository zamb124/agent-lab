"""Compiled Router and application control plane shared by transport and consumer tests."""

import os
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from pydantic import SecretStr

from core.ai.models import AIModelRecord
from core.ai.providers import AICapability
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
from scripts.dev.run import ROUTER_EXECUTABLE
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.llm_runtime import emulated_model_policy
from tests.fixtures.router_billing import AGE, service
from tests.fixtures.services import LiveStack
from tests.fixtures.test_database_env import (
    TEST_IDENTITY_PUBLIC,
    TEST_ROUTER_CONTROL_TOKEN,
    router_identity_env,
)
from tests.router.client import running_router


@pytest.fixture
async def openai_chat_deployment() -> AsyncIterator[None]:
    """The test origin publishes the same model for both wire methods."""
    record = AIModelRecord(
        provider="openai", model_id="upstream", capabilities=(AICapability.LLM_CHAT,),
        payload={"endpoints": ["chat/completions", "responses"]},
    )
    _ = await AIModelRecord.set(record)
    try:
        yield
    finally:
        _ = await AIModelRecord.delete_by_id(record.ai_model_id)


@pytest.fixture(scope="session")
def router_executable(live_stack: LiveStack, pytestconfig: pytest.Config) -> Path:
    _ = live_stack.http("router")
    selected = pytestconfig.getoption("--router-executable")
    if selected is None:
        return ROUTER_EXECUTABLE
    if not isinstance(selected, str):
        raise pytest.UsageError("--router-executable requires a path")
    executable = Path(selected).resolve()
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise pytest.UsageError("--router-executable must name an executable file")
    return executable


@pytest.fixture
def control(platform_redis_client: RedisClient) -> RouterControl:
    preference = EgressRoutePreference(platform_redis_client, ProxyConfig())
    policy = emulated_model_policy()
    return RouterControl(service(), RouterEgress(uuid4().hex, ProxyPool(), preference, policy=policy), max_rate_age=AGE)


@pytest.fixture
async def catalog_router(
    router_executable: Path, emulator_server: EmulatorServer, authz_service: AuthzService,
    control: RouterControl, monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[BaseSettings]:
    """No replica, no external credentials. Tests supply provider configuration to control."""
    settings = get_settings()
    isolated = settings.model_copy(update={"llm": LLMConfig(), "proxy": ProxyConfig(router=control.egress.policy)})
    deployment = RouterDeployment(service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", inference_project="inference")
    access = RouterApplicationAccess(authz_service, control, deployment, isolated.llm, ProxyConfig(enabled=False))
    async with serve_router_control(router_executable, emulator_server, access) as url:
        monkeypatch.setattr(settings.server, "router_service_url", url.removesuffix("/v1"))
        yield isolated


@asynccontextmanager
async def serve_router_control(
    router_executable: Path, emulator_server: EmulatorServer, access: RouterApplicationAccess, *, replica: str | None = None,
) -> AsyncGenerator[str]:
    """Run the compiled Router against this test's control plane."""
    app = FastAPI()
    app.add_api_route("/control/{action}", RouterControlHttp(access, identity_public_key=TEST_IDENTITY_PUBLIC).handle, methods=["POST"])
    with emulator_server.serve(app) as origin:
        env = router_identity_env()
        if access.catalog_revision:
            env["ROUTER_CATALOG_REVISION"] = access.catalog_revision
        async with running_router(router_executable, origin + "/control", replica=replica, identity=env) as (url, _):
            yield url
