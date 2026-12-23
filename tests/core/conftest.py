"""Shared fixtures for tests/core (live LLM network tests)."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import cast

import pytest
from _pytest.nodes import Item
from pydantic import SecretStr

from core.ai.free_pool import PlatformFreeModelsCache
from core.ai.models import AIModelRecord
from core.ai.router_access import RouterApplicationAccess
from core.ai.router_control import RouterControl
from core.ai.router_routes import FlowPoolGrant, RouterDeployment
from core.authz import AuthzService
from core.clients.redis_client import RedisClient
from core.config import ProxyConfig, get_settings, set_settings
from core.config.base import BaseSettings
from core.config.loader import get_config_paths, load_json_config, merge_configs
from core.models.identity_models import SYSTEM_COMPANY_ID
from core.types import JsonObject, require_json_object
from tests.core.clients.live_llm_provider_helpers import (
    CatalogReader,
    LiveCatalog,
    LiveRouterChat,
    catalog_snapshot,
    configured_free_pool_providers,
    configured_provider,
    live_scope,
    read_catalog_snapshot,
)
from tests.fixtures.emulators import EmulatorServer
from tests.fixtures.llm_runtime import is_live_api_key, make_test_llm_models_service
from tests.fixtures.router_gateway import control as control
from tests.fixtures.router_gateway import router_executable as router_executable
from tests.fixtures.router_gateway import serve_router_control
from tests.fixtures.shared_setup import SharedFixture, SharedSetup
from tests.fixtures.test_database_env import TEST_ROUTER_CONTROL_TOKEN

__all__ = ["_live_tests_use_conf_local_llm_keys"]


def _merged_file_config() -> JsonObject:
    merged: JsonObject = {}
    for config_path in get_config_paths():
        layer = load_json_config(config_path, silent=True)
        if layer:
            merged = merge_configs(merged, layer)
    return merged


def _provider_env_api_key_name(provider: str) -> str:
    return f"LLM__{provider.upper()}__API_KEY"


@pytest.fixture(autouse=True)
def _live_tests_use_conf_local_llm_keys(request: pytest.FixtureRequest) -> Iterator[None]:
    item = cast(Item, request.node)
    if item.get_closest_marker("network") is None:
        yield
        return

    merged = _merged_file_config()
    llm_value = merged.get("llm")
    if not isinstance(llm_value, dict):
        yield
        return
    llm_config = require_json_object(llm_value, "llm")

    overrides: dict[str, str] = {}
    for provider, provider_value in llm_config.items():
        if not isinstance(provider_value, dict):
            continue
        provider_config = require_json_object(provider_value, f"llm.{provider}")
        api_key_value = provider_config.get("api_key")
        if not isinstance(api_key_value, str) or not api_key_value.strip():
            continue
        file_api_key = api_key_value.strip()
        if not is_live_api_key(file_api_key):
            continue

        env_key = _provider_env_api_key_name(provider)
        if not is_live_api_key(os.environ.get(env_key)):
            overrides[env_key] = file_api_key

    if not overrides:
        yield
        return
    previous = get_settings()
    with pytest.MonkeyPatch.context() as env:
        for name, value in overrides.items():
            env.setenv(name, value)
        try:
            set_settings(BaseSettings())
            yield
        finally:
            set_settings(previous)


@pytest.fixture
def discover_live_catalog(shared_setup: SharedSetup) -> CatalogReader:
    """One discovery per provider and run. Readers get independent model objects."""
    async def fetch(provider: str) -> list[AIModelRecord]:
        _ = configured_provider(provider)
        return await make_test_llm_models_service().discover_model_records_by_provider(provider)

    async def discover(
        provider: str, *, setup: SharedSetup = shared_setup, load: LiveCatalog = fetch,
    ) -> list[AIModelRecord]:
        snapshot = await setup.catalog(
            SharedFixture.discover_live_catalog, lambda: catalog_snapshot(provider, load), provider=provider,
        )
        return read_catalog_snapshot(snapshot)

    return discover


@pytest.fixture
async def live_router_chat(
    system_user_id: str, router_executable: Path, emulator_server: EmulatorServer, authz_service: AuthzService,
    control: RouterControl, platform_free_cache_key: str, platform_redis_client: RedisClient,
) -> AsyncIterator[LiveRouterChat]:
    """Grant only verified free evaluations to the system user, isolated from other workers."""
    settings = get_settings()
    pools = [
        FlowPoolGrant(
            company_id=SYSTEM_COMPANY_ID, user_id=system_user_id, project_id="evaluation",
            proxy_scope=live_scope(provider), egress="direct",
        )
        for provider in configured_free_pool_providers()
    ]
    deployment = RouterDeployment(
        service_token=SecretStr(TEST_ROUTER_CONTROL_TOKEN), network="test", flow_pools=pools, inference_project="inference",
    )
    access = RouterApplicationAccess(
        authz_service, control, deployment, settings.llm, ProxyConfig(enabled=False),
        PlatformFreeModelsCache(platform_redis_client, settings),
    )
    async with serve_router_control(router_executable, emulator_server, access) as url:
        yield LiveRouterChat(system_user_id, url, platform_redis_client, platform_free_cache_key)
