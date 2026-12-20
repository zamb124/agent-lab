"""Код редактора публикуется тем же API, что и функция в графе."""

from __future__ import annotations

import json

import pytest

from apps.flows.src.code_templates import curated_example_templates, starter_template_code
from apps.flows.tools.builtin_specs import builtin_tool_ids
from core.capabilities import CAPABILITY_LANGUAGES, CapabilityLanguage, CodeValidationRequest
from core.capabilities.models import function_sandbox_policy
from core.clients.sandbox_client import SandboxClient
from core.types import JsonObject, JsonValue
from tests.sandbox.publication import signed_invocation
from tests.sandbox.tool_cases import GRAPH_ONLY
from tests.sandbox.tool_vm import ToolVm


@pytest.mark.asyncio
@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.timeout(2400, func_only=True)
async def test_editor_examples_publish_distinct_debug_programs(
    sandbox_client: SandboxClient,
    language: CapabilityLanguage,
    system_user_id: str,
    unique_id: str,
) -> None:
    catalog = await sandbox_client.manifest()
    for code in (
        starter_template_code(language),
        *(ex.code for ex in curated_example_templates(language)),
    ):
        ids: set[str] = set()
        for debug in (False, True):
            _, context = signed_invocation(system_user_id, unique_id, [])
            request = CodeValidationRequest(
                kind="node",
                context=context,
                language=language,
                code=code,
                debug=debug,
                capability_manifest=catalog,
                wall_time_limit_seconds=90,
                sandbox=function_sandbox_policy(90),
            )
            result = await sandbox_client.validate(request, timeout=250)
            assert result.valid and result.program_id, result.error
            ids.add(result.program_id)
        assert len(ids) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.timeout(480, func_only=True)
@pytest.mark.parametrize(
    "tool,arguments,expected",
    [
        ("calculator", {"expression": "6*7"}, "Результат: 42"),
        ("wiki_parse_markdown", {"markdown": "# SDK"}, {"notice_count": 0, "notices": []}),
    ],
)
async def test_tool_template_invokes_only_the_selected_tool(
    sandbox_client: SandboxClient,
    language: CapabilityLanguage,
    system_user_id: str,
    unique_id: str,
    tool: str,
    arguments: JsonObject,
    expected: JsonValue,
) -> None:
    catalog = await sandbox_client.manifest()
    tools = builtin_tool_ids()
    published = sorted(
        item.name.removeprefix("tools.")
        for item in catalog.capabilities
        if item.name.startswith("tools.")
        and item.name.removeprefix("tools.") in tools
        and language in item.languages
    )
    assert published == sorted(tools - GRAPH_ONLY)
    sources = await sandbox_client.tool_sources(language, published)
    for name, source in zip(published, sources, strict=True):
        assert json.dumps(name) in source, name
    code = sources[published.index(tool)]
    answer = await ToolVm().run(
        sandbox_client,
        language,
        system_user_id,
        tool,
        code,
        arguments,
        execution_id=unique_id,
    )
    assert answer.status == "completed" and answer.result == {"result": expected}, answer.error
