"""Sandbox publishes one immutable program per key and grants a fresh invocation per test."""

import json
from collections.abc import Iterator

import pytest
from pydantic import TypeAdapter

from apps.flows.tools.builtin_catalog import builtin_tools
from apps.flows.tools.builtin_specs import builtin_tool_ids
from core.capabilities import CAPABILITY_LANGUAGES, CapabilityLanguage
from core.capabilities.models import CapabilityManifest
from core.clients.sandbox_client import SandboxClient
from tests.fixtures.shared_setup import SharedFixture, SharedSetup
from tests.sandbox.evidence import FunctionRequest, observe
from tests.sandbox.publication import SandboxSdk
from tests.sandbox.tool_cases import (
    CLIENT_CALLS,
    GOOGLE_CALLS,
    GRAPH_ONLY,
)
from tests.sandbox.tool_vm import PROGRAMS, Publications, ToolVm


@pytest.fixture(scope="session")
def sdk(sandbox_client: SandboxClient, sdk_manifest: CapabilityManifest) -> SandboxSdk:
    return SandboxSdk(sandbox_client, sdk_manifest)


@pytest.fixture
async def tool_sources(
    sdk: SandboxSdk, language: CapabilityLanguage, shared_setup: SharedSetup,
) -> dict[str, str]:
    async def fetch() -> str:
        tools = builtin_tool_ids()
        published = sorted(
            item.name.removeprefix("tools.")
            for item in sdk.manifest.capabilities
            if item.name.startswith("tools.")
            and item.name.removeprefix("tools.") in tools
            and language in item.languages
        )
        assert published == sorted(tools - GRAPH_ONLY)
        sources = dict(zip(published, await sdk.client.tool_sources(language, published), strict=True))
        for name, source in sources.items():
            assert json.dumps(name) in source, name
        return json.dumps(sources)

    raw = await shared_setup.catalog(SharedFixture.tool_sources, fetch, language=language)
    return TypeAdapter(dict[str, str]).validate_json(raw, strict=True)


@pytest.fixture(scope="session")
def publications(shared_setup: SharedSetup) -> Publications:
    assert set(PROGRAMS) == set(CAPABILITY_LANGUAGES)
    assert {name for name, tool in builtin_tools().items() if not tool.listed_in_platform_tool_docs} == GRAPH_ONLY
    for prefix, cases in [
        (("local_", "flows_editor_"), CLIENT_CALLS),
        (("gdocs_", "sheets_"), GOOGLE_CALLS),
    ]:
        assert {name for name in builtin_tool_ids() if name.startswith(prefix)} == set(cases)
    return Publications(shared_setup.directory / "programs")


@pytest.fixture
def vm(publications: Publications, request: FunctionRequest, sdk: SandboxSdk) -> Iterator[ToolVm]:
    guest = ToolVm(publications, request, sdk)
    yield guest
    for language, name, outcome in sorted(guest.observed):
        observe(request, language, name, outcome)
