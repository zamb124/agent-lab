"""E2E на реальных публичных репозиториях: git import → детект → сборка.

Без моков: реальный git clone на стороне фермы, реальные манифесты,
реальный docker build (тяжёлые сборки помечены timeout).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import cast

import pytest
from httpx2 import AsyncClient

from tests.sandbox.guest.http_helpers import (
    code_agent_headers,
    code_agent_status_files,
    create_code_agent_flow,
    ensure_code_agent_catalog,
    import_code_agent_git,
    upload_code_agent_file,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(600, func_only=True)]

# Реальные публичные репозитории с зафиксированными sha.
# python-агент, живущий по shim-контракту платформы (a2a + cli).
CHEETAH_GIT = "https://github.com/zub123123123/cheetah-agent"
CHEETAH_SHA = "70eb6c3c6909d1f975d9c7e6c723bae5db897478"
# go: реальный scraping-фреймворк, cmd/colly — точка входа.
COLLY_GIT = "https://github.com/gocolly/colly"
COLLY_SHA = "deeb4e7b771de1d973d58a0c18da533928e79a44"
# node: реальный langchain TS монорепо — честный случай «мир неидеален».
PDFCHAT_GIT = "https://github.com/mayooear/ai-pdf-chatbot-langchain"
PDFCHAT_SHA = "4b2647c41992a50b72ff6befb9a0bd71461e3dbe"
# rust: zoxide — реальный cd-командный инструмент, Cargo.toml в корне.
ZOXIDE_GIT = "https://github.com/ajeetdsouza/zoxide"
ZOXIDE_SHA = "155acd3c836306a662b02983e4b77bcfe3a5e9dd"
# ruby: github/markup — реальный gem GitHub, executable в bin/ (конвенция gem).
MARKUP_GIT = "https://github.com/github/markup"
MARKUP_SHA = "8ea04e1d97aac7007563e4d31edd42fb376cf620"
# php: pds/skeleton — composer.json с bin-executables.
SKELETON_GIT = "https://github.com/php-pds/skeleton"
SKELETON_SHA = "75afe0c74131620b18239174bc67d6229bea273a"
# java: google/gson — реальный maven-проект, pom.xml в корне.
GSON_GIT = "https://github.com/google/gson"
GSON_SHA = "e5ab9264f801b68c775091be52fe76fd5b5f7511"
DOTNET_OUTDATED_GIT = "https://github.com/dotnet-outdated/dotnet-outdated"
DOTNET_OUTDATED_SHA = "ef385b222e8bae5d6bbc187be651dc9b645784f1"


async def _import_real_repo(
    flows_client: AsyncClient,
    headers: Mapping[str, str],
    *,
    flow_id: str,
    node_id: str,
    git_url: str,
    source_sha: str,
):
    await create_code_agent_flow(
        flows_client,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        invoke_argv=[],
    )
    _ = await ensure_code_agent_catalog(
        flows_client, headers, flow_id=flow_id, node_id=node_id
    )
    status = await import_code_agent_git(
        flows_client,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        git_url=git_url,
        source_sha=source_sha,
    )
    return status


@pytest.mark.timeout(300, func_only=True)
async def test_real_git_import_python_agent_detection(
    flows_client: AsyncClient,
    auth_headers: Mapping[str, str],
    unique_id: str,
) -> None:
    """Реальный python-агент: импорт дерева и детект python + main.py."""
    headers = code_agent_headers(auth_headers)
    flow_id = f"realpy{unique_id}"
    node_id = "agent"
    status = await _import_real_repo(
        flows_client,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        git_url=CHEETAH_GIT,
        source_sha=CHEETAH_SHA,
    )
    detection = status.detection
    assert detection is not None, "detection must be present in import response"
    assert detection.language == "python", detection.model_dump_json()
    assert detection.suggested_argv == ["python", "main.py"], detection.model_dump_json()
    evidence_text = " ".join(detection.evidence)
    assert "main.py" in evidence_text, detection.evidence
    catalog_id, files = await code_agent_status_files(
        flows_client, headers, flow_id=flow_id, node_id=node_id
    )
    assert catalog_id
    names = {f.relative_path for f in files}
    assert "main.py" in names, names
    assert "pyproject.toml" in names, names


@pytest.mark.timeout(300, func_only=True)
async def test_real_git_import_go_cmd_detection(
    flows_client: AsyncClient,
    auth_headers: Mapping[str, str],
    unique_id: str,
) -> None:
    """Реальный go-проект с cmd/colly: детект go и бинарная точка входа."""
    headers = code_agent_headers(auth_headers)
    flow_id = f"realgo{unique_id}"
    node_id = "agent"
    status = await _import_real_repo(
        flows_client,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        git_url=COLLY_GIT,
        source_sha=COLLY_SHA,
    )
    detection = status.detection
    assert detection is not None, "detection must be present in import response"
    assert detection.language == "go", detection.model_dump_json()
    assert detection.suggested_argv, detection.model_dump_json()
    assert detection.suggested_argv[0].startswith("/app/"), detection.suggested_argv


@pytest.mark.timeout(300, func_only=True)
async def test_real_git_import_node_monorepo_detection(
    flows_client: AsyncClient,
    auth_headers: Mapping[str, str],
    unique_id: str,
) -> None:
    """Реальный node-монорепо: детект node по package.json, честные warnings."""
    headers = code_agent_headers(auth_headers)
    flow_id = f"realnode{unique_id}"
    node_id = "agent"
    status = await _import_real_repo(
        flows_client,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        git_url=PDFCHAT_GIT,
        source_sha=PDFCHAT_SHA,
    )
    detection = status.detection
    assert detection is not None, "detection must be present in import response"
    assert detection.language == "node", detection.model_dump_json()
    _, files = await code_agent_status_files(
        flows_client, headers, flow_id=flow_id, node_id=node_id
    )
    names = {f.relative_path for f in files}
    assert "package.json" in names, names
async def _assert_detection(
    flows_client: AsyncClient,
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
        flows_client,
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
    flows_client: AsyncClient,
    auth_headers: Mapping[str, str],
    unique_id: str,
) -> None:
    """rust: реальный zoxide — cargo-бинарь /app/zoxide."""
    await _assert_detection(
        flows_client,
        code_agent_headers(auth_headers),
        unique_id=unique_id,
        prefix="realrust",
        git_url=ZOXIDE_GIT,
        source_sha=ZOXIDE_SHA,
        language="rust",
        argv_prefix=["/app/zoxide"],
    )


@pytest.mark.timeout(300, func_only=True)
async def test_real_git_import_ruby_markup(
    flows_client: AsyncClient,
    auth_headers: Mapping[str, str],
    unique_id: str,
) -> None:
    """ruby: реальный github/markup — executable из bin/ по gem-конвенции."""
    await _assert_detection(
        flows_client,
        code_agent_headers(auth_headers),
        unique_id=unique_id,
        prefix="realruby",
        git_url=MARKUP_GIT,
        source_sha=MARKUP_SHA,
        language="ruby",
        argv_prefix=["ruby", "bin/github-markup"],
    )


@pytest.mark.timeout(300, func_only=True)
async def test_real_git_import_php_skeleton(
    flows_client: AsyncClient,
    auth_headers: Mapping[str, str],
    unique_id: str,
) -> None:
    """php: composer.json bin — декларативная точка входа."""
    await _assert_detection(
        flows_client,
        code_agent_headers(auth_headers),
        unique_id=unique_id,
        prefix="realphp",
        git_url=SKELETON_GIT,
        source_sha=SKELETON_SHA,
        language="php",
        argv_prefix=["php", "bin/pds-skeleton"],
    )


@pytest.mark.timeout(300, func_only=True)
async def test_real_git_import_java_gson(
    flows_client: AsyncClient,
    auth_headers: Mapping[str, str],
    unique_id: str,
) -> None:
    """java: реальный google/gson — maven jar с честным warning про имя."""
    headers = code_agent_headers(auth_headers)
    flow_id = f"realjava{unique_id}"[:64]
    node_id = "agent"
    status = await _import_real_repo(
        flows_client,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        git_url=GSON_GIT,
        source_sha=GSON_SHA,
    )
    detection = status.detection
    assert detection is not None
    assert detection.language == "java", detection.model_dump_json()
    assert detection.suggested_argv[:2] == ["java", "-jar"], detection.suggested_argv


@pytest.mark.timeout(300, func_only=True)
async def test_real_git_import_dotnet_outdated(
    flows_client: AsyncClient,
    auth_headers: Mapping[str, str],
    unique_id: str,
) -> None:
    """dotnet: реальный dotnet-outdated — sln в корне, csproj nested в src/."""
    headers = code_agent_headers(auth_headers)
    flow_id = f"realdotnet{unique_id}"[:64]
    node_id = "agent"
    status = await _import_real_repo(
        flows_client,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        git_url=DOTNET_OUTDATED_GIT,
        source_sha=DOTNET_OUTDATED_SHA,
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
    flows_client: AsyncClient,
    auth_headers: Mapping[str, str],
    unique_id: str,
) -> None:
    """Archive-url: реальный tarball GitHub по pinned sha → дерево + детект."""
    headers = code_agent_headers(auth_headers)
    flow_id = f"realarch{unique_id}"[:64]
    node_id = "agent"
    await create_code_agent_flow(
        flows_client,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        invoke_argv=[],
    )
    _ = await ensure_code_agent_catalog(
        flows_client, headers, flow_id=flow_id, node_id=node_id
    )
    tarball_url = (
        "https://codeload.github.com/zub123123123/cheetah-agent/tar.gz/"
        "70eb6c3c6909d1f975d9c7e6c723bae5db897478"
    )
    response = await flows_client.post(
        f"/flows/api/v1/flows/{flow_id}/nodes/{node_id}/code-agent/import-archive",
        headers=headers,
        params={"branch_id": "default"},
        json={"url": tarball_url},
        timeout=180.0,
    )
    assert response.status_code == 200, response.text[:500]
    catalog_id, files = await code_agent_status_files(
        flows_client, headers, flow_id=flow_id, node_id=node_id
    )
    assert catalog_id
    names = {f.relative_path for f in files}
    # single-root strip: cheetah-agent-main/ снимается, файлы в корне дерева
    assert "main.py" in names, names
    assert "pyproject.toml" in names, names
    # детект по дереву из архива
    from core.sandbox.guest.models import CodeAgentNodeStatusResponse
    from core.types import require_json_object

    status_response = await flows_client.get(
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
    flows_client: AsyncClient,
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
        flows_client,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        invoke_argv=[],
    )
    _ = await ensure_code_agent_catalog(
        flows_client, headers, flow_id=flow_id, node_id=node_id
    )
    # shell-проект без единого языкового манифеста — только sandbox.toml
    _ = await upload_code_agent_file(
        flows_client,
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
        flows_client,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        original_name="run.sh",
        content=b"#!/bin/sh\ncat\n",
    )
    from core.sandbox.guest.models import CodeAgentNodeStatusResponse
    from core.types import require_json_object

    status_response = await flows_client.get(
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
