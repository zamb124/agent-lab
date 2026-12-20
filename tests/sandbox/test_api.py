"""Один HTTP-контракт исполнения и валидации для всех языков."""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from core.capabilities import CAPABILITY_LANGUAGES, CapabilityLanguage
from core.capabilities.models import (
    SANDBOX_ANALYZE_PATH,
    SANDBOX_EXEC_PATH,
    SANDBOX_LSP_PREFIX,
    SANDBOX_VALIDATE_PATH,
    CodeLspSessionCreateRequest,
)


async def test_process_gateway_and_execution_health(sandbox_services: dict[str, str]) -> None:
    async with AsyncClient(base_url=sandbox_services["sandbox"], trust_env=False) as client:
        assert (await client.get("/health/live")).status_code == 204
        assert (await client.get("/health/ready")).status_code == 204
        assert (await client.get("/health")).json() == {"status": "ok", "service": "sandbox"}


@pytest.mark.parametrize("path", [SANDBOX_EXEC_PATH, SANDBOX_VALIDATE_PATH])
@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
async def test_sandbox_requires_program_body(
    sandbox_services: dict[str, str], path: str, language: CapabilityLanguage
) -> None:
    async with AsyncClient(base_url=sandbox_services["sandbox"], trust_env=False) as client:
        response = await client.post(path, json={"language": language})
    assert response.status_code == 422
    assert "missing field" in response.text or "unknown field" in response.text


@pytest.mark.parametrize("path", [SANDBOX_EXEC_PATH, SANDBOX_VALIDATE_PATH, SANDBOX_ANALYZE_PATH, f"{SANDBOX_LSP_PREFIX}/session"])
async def test_commands_require_post(sandbox_services: dict[str, str], path: str) -> None:
    async with AsyncClient(base_url=sandbox_services["sandbox"], trust_env=False) as client:
        assert (await client.get(path)).status_code == 405


async def test_lsp_owns_workspace(sandbox_services: dict[str, str]) -> None:
    async with AsyncClient(base_url=sandbox_services["sandbox"], trust_env=False) as client:
        response = await client.post(
            f"{SANDBOX_LSP_PREFIX}/session",
            json={"language": "python", "source": "", "files": []},
        )
    assert response.status_code == 400
    assert "message" in response.json()["detail"]


async def test_lsp_session_language_and_close(sandbox_client, sandbox_services: dict[str, str]) -> None:
    async with AsyncClient(base_url=sandbox_services["sandbox"], trust_env=False, timeout=30) as client:
        session = await sandbox_client.create_lsp_session(
            CodeLspSessionCreateRequest(language="python", source="def run(args, state): return 1")
        )
        path = f"{SANDBOX_LSP_PREFIX}/python/session/{session.session_id}"
        other = f"{SANDBOX_LSP_PREFIX}/go/session/{session.session_id}"
        try:
            assert (await client.get(other)).status_code == 404
            assert (await client.delete(other)).status_code == 204
            assert (await client.get(path)).status_code == 204
        finally:
            assert (await client.delete(path)).status_code == 204
        assert (await client.get(path)).status_code == 404
