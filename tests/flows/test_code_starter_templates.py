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
    CapabilityExecutionContext,
    CapabilityExecutionTokenClaims,
    CapabilityLanguage,
    CapabilityManifest,
    CodeExecutionResponse,
    CodeValidationRequest,
    execution_token_exp,
    issue_execution_token,
    locked_down_code_sandbox_policy,
)
from core.capabilities.models import SANDBOX_EXEC_PATH
from core.docs.models import CodeTemplate
from core.types import require_json_object
from tests.capabilities.capability_language_helpers import fetch_manifest
from tests.sandbox.publication import publish_function

pytestmark = pytest.mark.timeout(180)

LANGUAGES: list[CapabilityLanguage] = ["python", "javascript", "typescript", "go", "csharp"]


async def _fetch_starter_template(
    flows_client_http: AsyncClient,
    auth_headers: Mapping[str, str],
    language: CapabilityLanguage,
) -> CodeTemplate:
    response = await flows_client_http.get(
        "/flows/api/v1/code/templates",
        headers=dict(auth_headers),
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
@pytest.mark.parametrize("language", LANGUAGES)
async def test_starter_template_served_with_schema(
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """REST отдаёт ровно один starter на язык с parameters_schema и нетривиальным кодом."""
    template = await _fetch_starter_template(flows_client_http, auth_headers_system, language)
    assert template.category == "starter", template.id
    assert template.parameters_schema is not None, template.id
    properties = require_json_object(
        template.parameters_schema["properties"], "properties"
    )
    assert "url" in properties, f"{language}: в schema нет входа url"
    assert len(template.code) > 200, f"{language}: стартер-тривиален"
    assert "http" in template.code, f"{language}: стартер не использует http-неймспейс"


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


def _execution_context() -> CapabilityExecutionContext:
    claims = CapabilityExecutionTokenClaims(
        company_id="system",
        user_id="test_user",
        flow_id="test_flow",
        branch_id="main",
        session_id="test_flow:test_context",
        task_id="test_task",
        context_id="test_context",
        channel="a2a",
        request_id="starter-test-request-id",
        exp=execution_token_exp(300),
    )
    return CapabilityExecutionContext(
        execution_token=issue_execution_token(claims),
        company_id=claims.company_id,
        user_id=claims.user_id,
        flow_id=claims.flow_id,
        branch_id=claims.branch_id,
        session_id=claims.session_id,
        task_id=claims.task_id,
        context_id=claims.context_id,
        channel=claims.channel,
        request_id=claims.request_id,
        trace_id="starter-test-trace-id",
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("language", LANGUAGES)
async def test_starter_executes_end_to_end(
    sandbox_services: dict[str, str],
    flows_client_http: AsyncClient,
    auth_headers_system: Mapping[str, str],
    language: CapabilityLanguage,
) -> None:
    """Стартер исполняется на реальном runner: http.get → parse JSON → state write → return.

    URL — loopback-positive manifest самого gateway (единственный разрешённый
    loopback в test-окружении): ответ JSON, поэтому цепочка разбора та же,
    что у пользователя с внешним API.
    """
    template = await _fetch_starter_template(flows_client_http, auth_headers_system, language)
    manifest_raw = await fetch_manifest(sandbox_services)
    manifest = CapabilityManifest.model_validate(manifest_raw)
    gateway = sandbox_services["sandbox"]
    manifest_url = f"{gateway}/sandbox/api/v1/capabilities/manifest"
    source = CodeValidationRequest(
        kind="node",
        language=language,
        code=template.code,
        wall_time_limit_seconds=120,
        sandbox=locked_down_code_sandbox_policy(
            wall_time_limit_seconds=120,
            cpu_time_limit_seconds=60,
            memory_limit_mb=256,
            filesystem_limit_mb=64,
            stdout_stderr_limit_bytes=1_048_576,
        ),
        context=_execution_context(),
        capability_manifest=manifest,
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
