"""Импорт реальных проектов и проверка манифестов."""

from __future__ import annotations

from collections.abc import Mapping
from typing import cast

import pytest
from httpx2 import AsyncClient

from tests.sandbox.guest import repositories
from tests.sandbox.guest.http_helpers import (
    code_agent_headers,
    code_agent_status_files,
    create_code_agent_flow,
    ensure_code_agent_catalog,
    import_code_agent_git,
    upload_code_agent_file,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(600, func_only=True)]


async def _import_real_repo(
    flows_client_http: AsyncClient,
    headers: Mapping[str, str],
    *,
    flow_id: str,
    node_id: str,
    git_url: str,
    source_sha: str,
):
    await create_code_agent_flow(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        invoke_argv=[],
    )
    _ = await ensure_code_agent_catalog(
        flows_client_http, headers, flow_id=flow_id, node_id=node_id
    )
    status = await import_code_agent_git(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        git_url=git_url,
        source_sha=source_sha,
    )
    return status


@pytest.mark.timeout(300, func_only=True)
async def test_real_git_import_python_agent_detection(
    flows_client_http: AsyncClient,
    auth_headers: Mapping[str, str],
    unique_id: str,
) -> None:
    """Реальный python-агент: импорт дерева и детект python + main.py."""
    headers = code_agent_headers(auth_headers)
    flow_id = f"realpy{unique_id}"
    node_id = "agent"
    status = await _import_real_repo(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        git_url=repositories.CHEETAH.url,
        source_sha=repositories.CHEETAH.sha,
    )
    detection = status.detection
    assert detection is not None, "detection must be present in import response"
    assert detection.language == "python", detection.model_dump_json()
    assert detection.suggested_argv == ["python", "main.py"], detection.model_dump_json()
    evidence_text = " ".join(detection.evidence)
    assert "main.py" in evidence_text, detection.evidence
    catalog_id, files = await code_agent_status_files(
        flows_client_http, headers, flow_id=flow_id, node_id=node_id
    )
    assert catalog_id
    names = {f.relative_path for f in files}
    assert "main.py" in names, names
    assert "pyproject.toml" in names, names


@pytest.mark.timeout(300, func_only=True)
async def test_real_git_import_go_cmd_detection(
    flows_client_http: AsyncClient,
    auth_headers: Mapping[str, str],
    unique_id: str,
) -> None:
    """Реальный go-проект с cmd/colly: детект go и бинарная точка входа."""
    headers = code_agent_headers(auth_headers)
    flow_id = f"realgo{unique_id}"
    node_id = "agent"
    status = await _import_real_repo(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        git_url=repositories.COLLY.url,
        source_sha=repositories.COLLY.sha,
    )
    detection = status.detection
    assert detection is not None, "detection must be present in import response"
    assert detection.language == "go", detection.model_dump_json()
    assert detection.suggested_argv, detection.model_dump_json()
    assert detection.suggested_argv[0].startswith("./"), detection.suggested_argv


@pytest.mark.timeout(300, func_only=True)
async def test_real_git_import_node_monorepo_detection(
    flows_client_http: AsyncClient,
    auth_headers: Mapping[str, str],
    unique_id: str,
) -> None:
    """Реальный node-монорепо: детект node по package.json, честные warnings."""
    headers = code_agent_headers(auth_headers)
    flow_id = f"realnode{unique_id}"
    node_id = "agent"
    status = await _import_real_repo(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        git_url=repositories.PDFCHAT.url,
        source_sha=repositories.PDFCHAT.sha,
    )
    detection = status.detection
    assert detection is not None, "detection must be present in import response"
    assert detection.language == "node", detection.model_dump_json()
    _, files = await code_agent_status_files(
        flows_client_http, headers, flow_id=flow_id, node_id=node_id
    )
    names = {f.relative_path for f in files}
    assert "package.json" in names, names


async def _assert_detection(
    flows_client_http: AsyncClient,
    headers: Mapping[str, str],
    *,
    unique_id: str,
    prefix: str,
    git_url: str,
    source_sha: str,
    language: str,
    argv_prefix: list[str],
) -> None:
    flow_id = f"{prefix}{unique_id}"[:64]
    node_id = "agent"
    status = await _import_real_repo(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        git_url=git_url,
        source_sha=source_sha,
    )
    detection = status.detection
    assert detection is not None, f"{language}: detection must be present"
    assert detection.language == language, detection.model_dump_json()
    if argv_prefix:
        assert detection.suggested_argv[: len(argv_prefix)] == argv_prefix, (
            detection.model_dump_json()
        )


@pytest.mark.timeout(300, func_only=True)
async def test_real_git_import_rust_zoxide(
    flows_client_http: AsyncClient,
    auth_headers: Mapping[str, str],
    unique_id: str,
) -> None:
    """rust: реальный zoxide — cargo-бинарь ./zoxide."""
    await _assert_detection(
        flows_client_http,
        code_agent_headers(auth_headers),
        unique_id=unique_id,
        prefix="realrust",
        git_url=repositories.ZOXIDE.url,
        source_sha=repositories.ZOXIDE.sha,
        language="rust",
        argv_prefix=["./zoxide"],
    )


@pytest.mark.timeout(300, func_only=True)
async def test_real_git_import_ruby_markup(
    flows_client_http: AsyncClient,
    auth_headers: Mapping[str, str],
    unique_id: str,
) -> None:
    """ruby: реальный github/markup — executable из bin/ по gem-конвенции."""
    await _assert_detection(
        flows_client_http,
        code_agent_headers(auth_headers),
        unique_id=unique_id,
        prefix="realruby",
        git_url=repositories.MARKUP.url,
        source_sha=repositories.MARKUP.sha,
        language="ruby",
        argv_prefix=["ruby", "bin/github-markup"],
    )


@pytest.mark.timeout(300, func_only=True)
async def test_real_git_import_php_skeleton(
    flows_client_http: AsyncClient,
    auth_headers: Mapping[str, str],
    unique_id: str,
) -> None:
    """php: composer.json bin — декларативная точка входа."""
    await _assert_detection(
        flows_client_http,
        code_agent_headers(auth_headers),
        unique_id=unique_id,
        prefix="realphp",
        git_url=repositories.SKELETON.url,
        source_sha=repositories.SKELETON.sha,
        language="php",
        argv_prefix=["php", "bin/pds-skeleton"],
    )


@pytest.mark.timeout(300, func_only=True)
async def test_real_git_import_java_gson(
    flows_client_http: AsyncClient,
    auth_headers: Mapping[str, str],
    unique_id: str,
) -> None:
    """java: реальный google/gson — maven jar с честным warning про имя."""
    headers = code_agent_headers(auth_headers)
    flow_id = f"realjava{unique_id}"[:64]
    node_id = "agent"
    status = await _import_real_repo(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        git_url=repositories.GSON.url,
        source_sha=repositories.GSON.sha,
    )
    detection = status.detection
    assert detection is not None
    assert detection.language == "java", detection.model_dump_json()
    assert detection.suggested_argv[:2] == ["java", "-jar"], detection.suggested_argv


@pytest.mark.timeout(300, func_only=True)
async def test_real_git_import_dotnet_outdated(
    flows_client_http: AsyncClient,
    auth_headers: Mapping[str, str],
    unique_id: str,
) -> None:
    """dotnet: реальный dotnet-outdated — sln в корне, csproj nested в src/."""
    headers = code_agent_headers(auth_headers)
    flow_id = f"realdotnet{unique_id}"[:64]
    node_id = "agent"
    status = await _import_real_repo(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        git_url=repositories.DOTNET_OUTDATED.url,
        source_sha=repositories.DOTNET_OUTDATED.sha,
    )
    detection = status.detection
    assert detection is not None
    assert detection.language == "dotnet", detection.model_dump_json()
    assert detection.suggested_argv[0] == "dotnet", detection.suggested_argv
    assert detection.suggested_argv[1].endswith(".dll"), detection.suggested_argv
    # Nested csproj — конвенция реальных .NET репо, имя dll честно требует проверки.
    assert any("dll" in warning for warning in detection.warnings), detection.warnings


@pytest.mark.timeout(300, func_only=True)
async def test_real_archive_url_import_python(
    flows_client_http: AsyncClient,
    auth_headers: Mapping[str, str],
    unique_id: str,
) -> None:
    """Archive-url: реальный tarball GitHub по pinned sha → дерево + детект."""
    headers = code_agent_headers(auth_headers)
    flow_id = f"realarch{unique_id}"[:64]
    node_id = "agent"
    await create_code_agent_flow(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        invoke_argv=[],
    )
    _ = await ensure_code_agent_catalog(
        flows_client_http, headers, flow_id=flow_id, node_id=node_id
    )
    response = await flows_client_http.post(
        f"/flows/api/v1/flows/{flow_id}/nodes/{node_id}/code-agent/import-archive",
        headers=headers,
        params={"branch_id": "default"},
        json={"url": repositories.CHEETAH.tarball},
        timeout=180.0,
    )
    assert response.status_code == 200, response.text[:500]
    catalog_id, files = await code_agent_status_files(
        flows_client_http, headers, flow_id=flow_id, node_id=node_id
    )
    assert catalog_id
    names = {f.relative_path for f in files}
    # single-root strip: cheetah-agent-main/ снимается, файлы в корне дерева
    assert "main.py" in names, names
    assert "pyproject.toml" in names, names
    # детект по дереву из архива
    from core.sandbox.guest.models import CodeAgentNodeStatusResponse
    from core.types import require_json_object

    status_response = await flows_client_http.get(
        f"/flows/api/v1/flows/{flow_id}/nodes/{node_id}/code-agent",
        headers=headers,
        params={"branch_id": "default"},
        timeout=30.0,
    )
    assert status_response.status_code == 200, status_response.text[:300]
    status = CodeAgentNodeStatusResponse.model_validate(
        require_json_object(cast(object, status_response.json()), "code_agent.status")
    )
    assert status.detection is not None
    assert status.detection.language == "python", status.detection.model_dump_json()
    assert status.detection.suggested_argv == ["python", "main.py"]


@pytest.mark.timeout(300, func_only=True)
async def test_generic_sandbox_toml_override(
    flows_client_http: AsyncClient,
    auth_headers: Mapping[str, str],
    unique_id: str,
) -> None:
    """generic: sandbox.toml — декларативный контракт для экзотики (shell/бинарники).

    Гарантия «любого кода»: даже без манифеста языка пользователь описывает
    запуск явно, детект читает argv из манифеста.
    """
    headers = code_agent_headers(auth_headers)
    flow_id = f"realgen{unique_id}"[:64]
    node_id = "agent"
    await create_code_agent_flow(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        invoke_argv=[],
    )
    _ = await ensure_code_agent_catalog(
        flows_client_http, headers, flow_id=flow_id, node_id=node_id
    )
    # shell-проект без единого языкового манифеста — только sandbox.toml
    _ = await upload_code_agent_file(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        original_name="sandbox.toml",
        content=(
            b'language = "generic"\n'
            b"\n"
            b"[build]\n"
            b'apt = ["curl"]\n'
            b"\n"
            b"[invoke]\n"
            b'argv = ["/bin/sh", "run.sh"]\n'
        ),
    )
    _ = await upload_code_agent_file(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        original_name="run.sh",
        content=b"#!/bin/sh\ncat\n",
    )
    from core.sandbox.guest.models import CodeAgentNodeStatusResponse
    from core.types import require_json_object

    status_response = await flows_client_http.get(
        f"/flows/api/v1/flows/{flow_id}/nodes/{node_id}/code-agent",
        headers=headers,
        params={"branch_id": "default"},
        timeout=30.0,
    )
    assert status_response.status_code == 200, status_response.text[:300]
    status = CodeAgentNodeStatusResponse.model_validate(
        require_json_object(cast(object, status_response.json()), "code_agent.status")
    )
    detection = status.detection
    assert detection is not None
    assert detection.language == "generic", detection.model_dump_json()
    assert detection.suggested_argv == ["/bin/sh", "run.sh"], detection.suggested_argv
    assert detection.apt == ["curl"], detection.apt
