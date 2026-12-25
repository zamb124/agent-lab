"""Клиент реального процесса Sandbox из тестового стека."""

from collections.abc import Callable, Mapping
from typing import Literal

import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.tools.base import BaseTool
from core.capabilities import (
    CapabilityDocumentation,
    CapabilityLanguage,
    CodeSandboxPolicy,
    locked_down_code_sandbox_policy,
)
from core.capabilities.models import SANDBOX_CAPABILITIES_PREFIX, CapabilityManifest
from core.clients.sandbox_client import SandboxClient
from tests.fixtures.shared_setup import SharedFixture, SharedSetup
from tests.sandbox.publication import SandboxActor, SandboxSdk

type BuiltinTool = Callable[[str], BaseTool]


@pytest.fixture(scope="session")
def builtin_tool(di: FlowsDi) -> BuiltinTool:
    """Use the tools already wired to the running Flows services."""
    return di.tool_registry.require_builtin


@pytest.fixture
def sdk_actor(system_user_id: str, unique_id: str) -> SandboxActor:
    return SandboxActor(
        system_user_id, unique_id, request_id=f"request-{unique_id}", trace_id=f"trace-{unique_id}",
    )


@pytest.fixture(scope="session")
def sandbox_client(di: FlowsDi, sandbox_services: dict[str, str]) -> SandboxClient:
    _ = sandbox_services
    return di.sandbox_client


@pytest.fixture(scope="session")
def library_sdk(sandbox_client: SandboxClient) -> SandboxSdk:
    """Run language libraries without granting platform capabilities."""
    return SandboxSdk(sandbox_client, CapabilityManifest(version="test", capabilities=[]))


@pytest.fixture(scope="session")
async def sdk_manifest(sandbox_client: SandboxClient, shared_setup: SharedSetup) -> CapabilityManifest:
    async def fetch() -> str:
        return (await sandbox_client.manifest()).model_dump_json()

    raw = await shared_setup.catalog(SharedFixture.sdk_manifest, fetch)
    return CapabilityManifest.model_validate_json(raw)


@pytest.fixture(scope="session")
def sdk(sandbox_client: SandboxClient, sdk_manifest: CapabilityManifest) -> SandboxSdk:
    return SandboxSdk(sandbox_client, sdk_manifest)


@pytest.fixture
async def sdk_documentation(
    language: CapabilityLanguage, sandbox_client: SandboxClient, shared_setup: SharedSetup,
) -> CapabilityDocumentation:
    async def fetch() -> str:
        return (await sandbox_client.get_documentation(language)).model_dump_json()

    raw = await shared_setup.catalog(SharedFixture.sdk_documentation, fetch, language=language)
    return CapabilityDocumentation.model_validate_json(raw)


def sandbox_capability_url(
    services: Mapping[str, str], endpoint: Literal["manifest", "testing-echo", "testing-paginated", "testing-flaky", "testing-redirect"],
) -> str:
    return f"{services['sandbox']}{SANDBOX_CAPABILITIES_PREFIX}/{endpoint}"


def sandbox_policy(
    wall_time_limit_seconds: int, *, cpu_seconds: int | None = None, memory_mb: int = 256,
) -> CodeSandboxPolicy:
    return locked_down_code_sandbox_policy(
        wall_time_limit_seconds=wall_time_limit_seconds,
        cpu_time_limit_seconds=wall_time_limit_seconds if cpu_seconds is None else cpu_seconds,
        memory_limit_mb=memory_mb,
        filesystem_limit_mb=64,
        stdout_stderr_limit_bytes=1_048_576,
    )
