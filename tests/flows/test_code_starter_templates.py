"""Живые тесты стартеров новой code-ноды на всех пяти языках.

Стартер — первое, что видит пользователь в пустой ноде: он обязан исполняться
на реальном runner без правок. Прогон полного цикла: REST templates → код →
execute через runner → http.get в loopback-positive manifest gateway →
разбор JSON → запись state. Внешний интернет в тестах не используется:
`args.url` подменяет дефолт, что одновременно проверяет контракт входов.
"""

from __future__ import annotations

from collections.abc import Mapping

import pytest
from httpx2 import AsyncClient

from apps.flows.src.models.code_api import TemplatesResponse
from core.capabilities import (
    CAPABILITY_LANGUAGES,
    CapabilityLanguage,
    CapabilityManifest,
    CodeExecutionResponse,
    CodeValidationRequest,
)
from core.capabilities.models import SANDBOX_EXEC_PATH
from core.docs.models import CodeTemplate
from core.types import require_json_object
from tests.fixtures.sandbox import sandbox_capability_url, sandbox_policy
from tests.flows.fixtures.editor import EditorTemplates
from tests.sandbox.publication import SandboxActor, publish_function

pytestmark = pytest.mark.timeout(180)


@pytest.fixture
async def starter_template(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> CodeTemplate:
    response = await flows_client_http.get(
        "/flows/api/v1/code/templates",
        headers=dict(auth_headers_system),
        params={"language": language, "category": "starter"},
        timeout=30,
    )
    _ = response.raise_for_status()
    payload = TemplatesResponse.model_validate(response.json())
    assert len(payload.templates) == 1, (
        f"{language}: ожидался ровно один starter, получено {len(payload.templates)}"
    )
    return payload.templates[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
async def test_starter_template_served_with_schema(
    starter_template: CodeTemplate,
    editor_templates: EditorTemplates,
    language: CapabilityLanguage,
) -> None:
    """REST отдаёт ровно один starter на язык с parameters_schema и нетривиальным кодом."""
    assert starter_template == editor_templates["starter-http-json"]
    assert starter_template.category == "starter", starter_template.id
    assert starter_template.parameters_schema is not None, starter_template.id
    properties = require_json_object(
        starter_template.parameters_schema["properties"], "properties"
    )
    assert "url" in properties, f"{language}: в schema нет входа url"
    assert len(starter_template.code) > 200, f"{language}: стартер-тривиален"
    assert "http" in starter_template.code, f"{language}: стартер не использует http-неймспейс"


@pytest.mark.asyncio
async def test_templates_filters_by_node_type_and_tags(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
) -> None:
    """Фильтры category/node_type/tags endpoint'а реально работают."""
    by_tag = await flows_client_http.get(
        "/flows/api/v1/code/templates",
        headers=dict(auth_headers_system),
        params={"language": "python", "tags": "starter,http"},
        timeout=30,
    )
    wrong_category = await flows_client_http.get(
        "/flows/api/v1/code/templates",
        headers=dict(auth_headers_system),
        params={"language": "python", "category": "no_such_category"},
        timeout=30,
    )
    _ = by_tag.raise_for_status()
    tagged = TemplatesResponse.model_validate(by_tag.json())
    assert len(tagged.templates) == 1, tagged
    assert tagged.templates[0].category == "starter", tagged.templates[0].id
    _ = wrong_category.raise_for_status()
    empty = TemplatesResponse.model_validate(wrong_category.json())
    assert empty.templates == [], empty


@pytest.mark.asyncio
@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
async def test_starter_executes_end_to_end(
    sdk_manifest: CapabilityManifest,
    sdk_actor: SandboxActor,
    sandbox_services: dict[str, str],
    editor_templates: EditorTemplates,
    language: CapabilityLanguage,
) -> None:
    """Стартер исполняется на реальном runner: http.get → parse JSON → state write → return.

    URL — loopback-positive manifest самого gateway (единственный разрешённый
    loopback в test-окружении): ответ JSON, поэтому цепочка разбора та же,
    что у пользователя с внешним API.
    """
    manifest_url = sandbox_capability_url(sandbox_services, "manifest")
    source = CodeValidationRequest(
        kind="node",
        language=language,
        code=editor_templates["starter-http-json"].code,
        wall_time_limit_seconds=120,
        sandbox=sandbox_policy(120, cpu_seconds=60),
        context=sdk_actor.context(),
        capability_manifest=sdk_manifest,
    )
    request = await publish_function(source, args={"url": manifest_url}, state={})
    async with AsyncClient(timeout=150) as client:
        response = await client.post(
            f"{sandbox_services['sandbox']}{SANDBOX_EXEC_PATH}",
            json=request.model_dump(mode="json"),
        )
    _ = response.raise_for_status()
    body = CodeExecutionResponse.model_validate(response.json())
    assert body.status == "completed", (
        f"{language}: стартер не исполнился — "
        f"{body.error.message if body.error is not None else body}"
    )
    result = require_json_object(body.result, "result")
    assert "capabilities" in result, f"{language}: return не содержит разобранный JSON — {str(result)[:300]}"
    state = require_json_object(body.state, "state")
    assert state.get("last_url") == manifest_url, f"{language}: state.last_url не записан — {state}"
