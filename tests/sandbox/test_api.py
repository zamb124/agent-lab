"""Один HTTP-контракт исполнения и валидации для всех языков."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from httpx2 import AsyncClient

from core.capabilities import CAPABILITY_LANGUAGES, CapabilityLanguage
from core.capabilities.models import (
    SANDBOX_ANALYZE_PATH,
    SANDBOX_EXEC_PATH,
    SANDBOX_LSP_PREFIX,
    SANDBOX_VALIDATE_PATH,
    CodeLspSession,
)


@pytest.mark.parametrize("path", [SANDBOX_EXEC_PATH, SANDBOX_VALIDATE_PATH])
@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
async def test_sandbox_requires_program_body(
    sandbox_services: dict[str, str], path: str, language: CapabilityLanguage
) -> None:
    async with AsyncClient(base_url=sandbox_services["sandbox"]) as client:
        response = await client.post(path, json={"language": language})
    assert response.status_code == 422
    errors = response.json()["detail"]
    fields = {item["loc"][-1] for item in errors}
    if path == SANDBOX_EXEC_PATH:
        assert {"program_id", "context", "timeout_seconds", "language"} <= fields
        assert any(item["type"] == "extra_forbidden" and item["loc"][-1] == "language" for item in errors)
    else:
        assert "language" not in fields
        assert {"context", "code"} <= fields


@pytest.mark.parametrize(
    ("path", "schema"),
    [
        (SANDBOX_EXEC_PATH, "CodeExecutionRequest"),
        (SANDBOX_VALIDATE_PATH, "CodeValidationRequest"),
        (SANDBOX_ANALYZE_PATH, "CodeContractAnalyzeRequest"),
        (f"{SANDBOX_LSP_PREFIX}/session", "CodeLspSessionCreateRequest"),
    ],
)
async def test_one_entrypoint_per_request(sandbox_app: FastAPI, path: str, schema: str) -> None:
    paths = sandbox_app.openapi()["paths"]
    owners = [
        candidate for candidate, methods in paths.items()
        if "post" in methods and "requestBody" in methods["post"]
        and methods["post"]["requestBody"]["content"].get("application/json", {}).get("schema", {}).get("$ref")
        == f"#/components/schemas/{schema}"
    ]
    assert owners == [path]


async def test_lsp_owns_workspace(sandbox_services: dict[str, str]) -> None:
    async with AsyncClient(base_url=sandbox_services["sandbox"], trust_env=False) as client:
        response = await client.post(
            f"{SANDBOX_LSP_PREFIX}/session",
            json={"language": "python", "source": "", "files": []},
        )
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][-1] == "files"


async def test_lsp_session_language_and_close(sandbox_services: dict[str, str]) -> None:
    async with AsyncClient(base_url=sandbox_services["sandbox"], trust_env=False, timeout=30) as client:
        response = await client.post(
            f"{SANDBOX_LSP_PREFIX}/session",
            json={"language": "python", "source": "def run(args, state): return 1"},
        )
        assert response.status_code == 200
        session = CodeLspSession.model_validate(response.json())
        path = f"{SANDBOX_LSP_PREFIX}/python/session/{session.session_id}"
        other = f"{SANDBOX_LSP_PREFIX}/go/session/{session.session_id}"
        try:
            assert (await client.get(other)).status_code == 404
            assert (await client.delete(other)).status_code == 204
            assert (await client.get(path)).status_code == 204
        finally:
            assert (await client.delete(path)).status_code == 204
        assert (await client.get(path)).status_code == 404
