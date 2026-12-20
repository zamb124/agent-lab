"""Полнота и точность живой документации /code/documentation для разработчика и агента.

Маркдаун — то, что читает разработчик агента и что можно отдать LLM: каждая capability
манифеста обязана быть задокументирована со сигнатурой и именем, неймспейсы — со всеми
методами языка, а раздел Imports — покрывать реальный allowlist библиотек песочницы
и точно описывать http-неймспейс. Без моков: живые flows + sandbox.
"""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from apps.flows.src.models.code_api import CodeDocumentationResponse
from core.capabilities.models import (
    CAPABILITY_LANGUAGES,
    CapabilityDocumentation,
    CapabilityLanguage,
)
from tests.capabilities.capability_language_helpers import SDK_POLICY

pytestmark = pytest.mark.timeout(120)

_GATEWAY_DOCUMENTATION = "/sandbox/api/v1/capabilities/documentation"


async def _gateway_documentation(
    sandbox_services: dict[str, str], language: CapabilityLanguage
) -> CapabilityDocumentation:
    async with AsyncClient(timeout=60.0) as client:
        response = await client.get(
            f"{sandbox_services['sandbox']}{_GATEWAY_DOCUMENTATION}",
            params={"language": language},
        )
    _ = response.raise_for_status()
    return CapabilityDocumentation.model_validate(response.json())


async def _flows_markdown(
    flows_client_http: AsyncClient,
    auth_headers_system: dict[str, str],
    language: str,
) -> str:
    response = await flows_client_http.get(
        "/flows/api/v1/code/documentation",
        params={"language": language},
        headers=auth_headers_system,
        timeout=60.0,
    )
    if response.status_code != 200:
        raise AssertionError(f"flows documentation {language}: {response.status_code}")
    body = CodeDocumentationResponse.model_validate(response.json())
    if body.markdown.strip() == "":
        raise AssertionError(f"flows documentation {language}: markdown is empty")
    return body.markdown


def _imports_section(markdown: str) -> str:
    start = markdown.index("## Imports")
    rest = markdown[start + len("## Imports"):]
    end = rest.find("\n## ")
    return rest if end < 0 else rest[:end]


@pytest.mark.asyncio
@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
async def test_documentation_covers_every_capability(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: dict[str, str],
    language: CapabilityLanguage,
) -> None:
    docs = await _gateway_documentation(sandbox_services, language)
    markdown = await _flows_markdown(flows_client_http, auth_headers_system, language)

    assert docs.capabilities, f"{language}: structured capabilities are empty"
    missing: list[str] = []
    for capability in docs.capabilities:
        if f"## `{capability.capability_name}`" not in markdown:
            missing.append(f"{language}: section `{capability.capability_name}` missing")
        if f"SDK: `{capability.label}`" not in markdown:
            missing.append(f"{language}: SDK label `{capability.label}` missing")
        if f"Signature: `{capability.signature}`" not in markdown:
            missing.append(f"{language}: signature `{capability.label}` missing")
    assert not missing, "documentation gaps:\n" + "\n".join(missing[:10])

    headings = markdown.count("\n## `")
    assert headings == len(docs.capabilities), (
        f"{language}: {headings} markdown sections != {len(docs.capabilities)} capabilities"
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
async def test_documentation_namespaces_list_every_method(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: dict[str, str],
    language: CapabilityLanguage,
) -> None:
    docs = await _gateway_documentation(sandbox_services, language)
    markdown = await _flows_markdown(flows_client_http, auth_headers_system, language)

    assert "## SDK namespaces" in markdown, f"{language}: namespaces section missing"
    missing: list[str] = []
    for namespace in docs.namespaces:
        bullet = f"- `{namespace.name}` ({namespace.type}):"
        if bullet not in markdown:
            missing.append(f"{language}: namespace bullet `{namespace.name}` missing")
            continue
        line_start = markdown.index(bullet)
        line_end = markdown.find("\n", line_start)
        line = markdown[line_start:line_end if line_end > 0 else len(markdown)]
        for method in namespace.methods:
            if f"`{method}`" not in line:
                missing.append(f"{language}: method `{namespace.name}.{method}` missing in bullet")
    assert not missing, "namespace gaps:\n" + "\n".join(missing[:10])

    methods = {capability.method for capability in docs.capabilities}
    assert "create" in methods or "Create" in methods, f"{language}: files.create missing"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "language, policy_key",
    [
        ("python", "PYTHON_ALLOWED_IMPORT_ROOTS"),
        ("javascript", "NODE_ALLOWED_PACKAGES"),
        ("typescript", "NODE_ALLOWED_PACKAGES"),
        ("go", "GO_ALLOWED_STDLIB_MODULES"),
        ("csharp", "CSHARP_ALLOWED_USINGS"),
    ],
)
async def test_documentation_imports_cover_sandbox_allowlist(
    policy_key: str,
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: dict[str, str],
    language: CapabilityLanguage,
) -> None:
    _ = await _gateway_documentation(sandbox_services, language)
    markdown = await _flows_markdown(flows_client_http, auth_headers_system, language)

    imports = _imports_section(markdown)
    missing = [
        f"{language}: module `{module}` missing in Imports"
        for module in SDK_POLICY[policy_key]
        if f"`{module}`" not in imports
    ]
    assert not missing, "imports gaps:\n" + "\n".join(missing[:10])


@pytest.mark.asyncio
async def test_python_documentation_http_methods_are_complete(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: dict[str, str],
) -> None:
    docs = await _gateway_documentation(sandbox_services, "python")
    markdown = await _flows_markdown(flows_client_http, auth_headers_system, "python")

    imports = _imports_section(markdown)
    http_methods = sorted(
        capability.method for capability in docs.capabilities if capability.namespace == "http"
    )
    assert len(http_methods) >= 7, f"http namespace too small: {http_methods}"
    missing = [
        f"http.{method} not mentioned in Imports prose"
        for method in http_methods
        if method != "request"
        and f"http.{method}" not in imports
        and f"/{method}" not in imports  # компактная цепочка http.get/post/put/...
    ]
    assert not missing, "http prose gaps:\n" + "\n".join(missing)
    assert "only `await http.get" not in markdown, "stale 'http.get only' phrasing is back"


@pytest.mark.asyncio
async def test_flows_markdown_matches_gateway_markdown(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: dict[str, str],
) -> None:
    docs = await _gateway_documentation(sandbox_services, "python")
    markdown = await _flows_markdown(flows_client_http, auth_headers_system, "python")
    assert markdown == docs.markdown, "flows serves different markdown than the gateway generates"
