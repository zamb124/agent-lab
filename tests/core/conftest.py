"""Shared fixtures for tests/core (live LLM network tests)."""

from __future__ import annotations

import os
from collections.abc import Iterator
from typing import cast

import pytest
from _pytest.nodes import Item
from pydantic import TypeAdapter

from core.ai.models import AIModelRecord
from core.config import get_settings, set_settings
from core.config.base import BaseSettings
from core.config.loader import get_config_paths, load_json_config, merge_configs
from core.types import JsonObject, require_json_object
from tests.core.clients.live_llm_provider_helpers import (
    LiveCatalog,
    configured_provider,
    live_catalog,
)
from tests.fixtures.llm_runtime import is_live_api_key, make_test_llm_models_service
from tests.fixtures.shared_setup import SharedFixture, SharedSetup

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


_CATALOG = TypeAdapter(list[AIModelRecord])


@pytest.fixture
def discover_live_catalog(shared_setup: SharedSetup) -> LiveCatalog:
    """One real discovery per provider and run. Readers get independent model objects."""
    async def discover(provider: str) -> list[AIModelRecord]:
        _ = configured_provider(provider)

        async def fetch() -> str:
            service = make_test_llm_models_service()
            records = await live_catalog(provider, service.discover_model_records_by_provider)
            return _CATALOG.dump_json(records).decode()

        snapshot = await shared_setup.catalog(SharedFixture.discover_live_catalog, fetch, provider=provider)
        return _CATALOG.validate_json(snapshot)

    return discover
