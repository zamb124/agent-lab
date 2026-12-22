"""Код редактора публикуется тем же API, что и функция в графе."""

from __future__ import annotations

import pytest

from apps.flows.src.code_templates import curated_example_templates, starter_templates
from core.capabilities import CAPABILITY_LANGUAGES, CapabilityLanguage
from core.types import JsonObject, JsonValue
from tests.sandbox.publication import SandboxActor, SandboxSdk
from tests.sandbox.tool_vm import ToolVm


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "language,code",
    [
        pytest.param(template.language, template.code, id=template.id)
        for group in zip(*(
            [*starter_templates(language), *curated_example_templates(language)]
            for language in CAPABILITY_LANGUAGES
        ), strict=True)
        for template in group
    ],
)
@pytest.mark.timeout(510, func_only=True)
async def test_editor_examples_publish_distinct_debug_programs(
    sdk: SandboxSdk,
    language: CapabilityLanguage,
    code: str,
    sdk_actor: SandboxActor,
) -> None:
    release = await sdk.publish(language, code, sdk_actor, timeout=250)
    debug = await sdk.publish(language, code, sdk_actor, debug=True, timeout=250)
    assert release.program_id != debug.program_id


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
    vm: ToolVm,
    tool_sources: dict[str, str],
    language: CapabilityLanguage,
    system_user_id: str,
    unique_id: str,
    tool: str,
    arguments: JsonObject,
    expected: JsonValue,
) -> None:
    answer = await vm.run(
        language,
        system_user_id,
        tool,
        tool_sources[tool],
        arguments,
        execution_id=unique_id,
    )
    assert answer.status == "completed" and answer.result == {"result": expected}, answer.error
