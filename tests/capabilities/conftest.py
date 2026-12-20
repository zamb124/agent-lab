from __future__ import annotations

from collections.abc import AsyncGenerator
from uuid import uuid4

import pytest

from apps.office.di import OfficeDi
from core.capabilities import CAPABILITY_LANGUAGES
from core.capabilities.document_operations import DocumentOperations
from core.di import require_di
from scripts.dev.editor_packages import ensure_editor_packages
from tests.capabilities.capability_language_helpers import tool_payloads
from tests.fixtures.service_processes import ServiceProcesses


@pytest.fixture(scope="session")
def code_lsp_toolchains_ready(sandbox_services: dict[str, str]) -> None:
    """Прогрев LSP cache: python/node/go/csharp language servers, один раз на сессию."""
    ensure_editor_packages()


@pytest.fixture
async def cross_language_tool_ids(
    flows_client_http,
    auth_headers_system: dict[str, str],
    unique_id: str,
) -> AsyncGenerator[dict[str, str], None]:
    tool_ids = {
        language: f"cap_{language}_{unique_id}_{uuid4().hex[:8]}"
        for language in CAPABILITY_LANGUAGES
    }
    try:
        for payload in tool_payloads(tool_ids):
            response = await flows_client_http.post(
                "/flows/api/v1/tools/",
                json=payload,
                headers=auth_headers_system,
            )
            response.raise_for_status()
        yield tool_ids
    finally:
        for tool_id in tool_ids.values():
            await flows_client_http.delete(
                f"/flows/api/v1/tools/{tool_id}",
                headers=auth_headers_system,
            )


@pytest.fixture
async def documents(service_processes: ServiceProcesses) -> DocumentOperations:
    return require_di(await service_processes.app("office"), OfficeDi).document_operations
