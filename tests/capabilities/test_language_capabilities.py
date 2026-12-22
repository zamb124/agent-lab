"""Общие проверки capability против реальных сервисов для каждого языка sandbox."""

from __future__ import annotations

from collections.abc import Mapping

import pytest
from httpx2 import AsyncClient

from core.capabilities import (
    CAPABILITY_LANGUAGES,
    CapabilityDocumentation,
    CapabilityLanguage,
    CapabilityManifest,
    CodeValidationRequest,
)
from core.capabilities.models import SANDBOX_EXEC_PATH
from core.types import require_json_object
from tests.capabilities.capability_language_helpers import (
    EXPECTED_FILE_BASE64,
    FLOW_UI_CAPABILITY_NAMES,
    INTERRUPT_PLATFORM_CAPABILITIES,
    STATIC_PLATFORM_CAPABILITIES,
    cross_language_tool_code,
    flow_ui_smoke_state,
    interrupt_capability_code,
    required_sdk_names,
    sdk_pairs,
    sdk_presence_code,
    static_capability_code,
)
from tests.capabilities.requests_factory import assert_meeting_schedule, meeting_window
from tests.fixtures.sandbox import sandbox_capability_url, sandbox_policy
from tests.flows.fixtures.editor import EditorCode
from tests.sandbox.publication import SandboxActor, publish_function

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.parametrize("language", CAPABILITY_LANGUAGES),
    pytest.mark.timeout(240),
]


async def test_documentation_describes_every_capability(
    language: CapabilityLanguage, sdk_documentation: CapabilityDocumentation, sdk_manifest: CapabilityManifest,
) -> None:
    capability_names = {item.name for item in sdk_manifest.capabilities}
    markdown = sdk_documentation.markdown

    assert "Capability API" in markdown
    assert f"Language: `{language}`" in markdown
    assert "## Imports" in markdown
    assert "### Parameters" in markdown
    assert "### Returns" in markdown
    assert "Input JSON Schema" in markdown
    for capability_name in capability_names:
        assert f"## `{capability_name}`" in markdown
    capability_docs = {item.capability_name: item for item in sdk_documentation.capabilities}
    assert capability_docs.keys() >= capability_names
    assert "flow_state" in {item.name for item in sdk_documentation.namespaces}
    files_create = capability_docs["files.create"]
    assert {field.path for field in files_create.input_fields} >= {
        "content",
        "original_name",
        "content_mode",
    }
    assert files_create.signature
    assert files_create.insert_text

    if language == "python":
        assert "async def run(args, state):" in markdown
        assert "await tools.calculator(" in markdown
        assert files_create.label == "files.create"
    elif language in {"javascript", "typescript"}:
        assert "async function run(args, state)" in markdown
        assert "export async function" not in markdown
        assert "await tools.calculator(" in markdown
        assert files_create.label == "files.create"
    elif language == "go":
        assert "func run(args map[string]any, state map[string]any) (any, error)" in markdown
        assert "tools.Calculator(" in markdown
        assert files_create.label == "files.Create"
    elif language == "csharp":
        assert (
            "async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)"
            in markdown
        )
        assert "await tools.Calculator(" in markdown
        assert files_create.label == "files.Create"
    else:
        raise AssertionError(f"Unsupported language: {language}")


@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
async def test_sdk_contains_every_manifest_capability(
    language: CapabilityLanguage,
    sdk_manifest: CapabilityManifest,
    sdk_documentation: CapabilityDocumentation,
    editor_code: EditorCode,
) -> None:
    required = required_sdk_names()
    assert required <= {item.name for item in sdk_manifest.capabilities}
    methods = [m for m in sdk_documentation.capabilities if m.capability_name in required]
    assert {m.capability_name for m in methods} == required
    # Verify both the names derived from the manifest and the names advertised to users.
    pairs = sdk_pairs(sdk_manifest, language)
    assert pairs
    pairs.update((m.namespace, m.method) for m in methods)
    state = await editor_code.run(sdk_presence_code(language, sorted(pairs)))
    assert state["sdk_method_count"] == len(pairs)


async def test_runs_every_static_platform_capability(
    language: CapabilityLanguage,
    sandbox_services: Mapping[str, str],
    sdk_manifest: CapabilityManifest,
    editor_code: EditorCode,
    unique_id: str,
) -> None:
    static_names = {item.name for item in sdk_manifest.capabilities if not item.name.startswith("tools.")}
    core_static = STATIC_PLATFORM_CAPABILITIES | INTERRUPT_PLATFORM_CAPABILITIES
    required_domains = {
        "files", "wiki", "documents", "networkle", "sync", "rag", "worktracker", "tables", "db", "images", "llm",
    }
    assert core_static <= static_names
    assert required_domains <= {name.partition(".")[0] for name in static_names}
    assert not {
        name for name in static_names - core_static
        if name.partition(".")[0] not in required_domains | {"sandbox"}
    }

    output = await editor_code.run(
        static_capability_code(language),
        state={
            "meeting_window": meeting_window(),
            "manifest_url": sandbox_capability_url(sandbox_services, "manifest"),
            "echo_url": sandbox_capability_url(sandbox_services, "manifest"),
            "file_name": f"capability-{language}-{unique_id}.txt",
            "speech_file_name": f"capability-{language}-{unique_id}.wav",
            "nested": {"value": "initial"},
            "files": [
                {
                    "file_id": "state-file-id",
                    "original_name": "state-file.txt",
                    "content_type": "text/plain",
                    "file_size": 0,
                }
            ],
            "user_id": f"user-{language}",
            "user_groups": ["capability"],
            "tool_results": {"seed_tool": {"ok": True}},
            "messages": [],
            "flow_ui": flow_ui_smoke_state(),
        },
    )
    results = require_json_object(output["capability_results"])
    assert set(results) == STATIC_PLATFORM_CAPABILITIES
    assert_meeting_schedule(results["calendar.list"])
    assert isinstance(results["files.create"], str) and results["files.create"]
    assert results["files.get_bytes"] == EXPECTED_FILE_BASE64
    assert isinstance(results["files.get_metadata"], str) and results["files.get_metadata"]
    assert isinstance(results["files.read"], str) and "capability smoke" in results["files.read"]
    assert results["files.replace"] == results["files.create"]
    assert results["files.edit"] == 1
    assert results["files.delete"] is True
    assert results["http.request"] == 200
    for method in ["get", "post", "put", "patch", "delete", "head"]:
        assert isinstance(results[f"http.{method}"], int)
    assert results["platform.request"] == "capabilities.v1"
    for level in ["debug", "info", "warning", "error"]:
        assert results[f"log.{level}"] is True
    assert results["state.get_nested"] == "initial"
    assert results["state.set_nested"] == "updated"
    assert results["state.merge"] is True
    assert results["state.get_files"] == 1
    assert results["state.find_file"] == "state-file.txt"
    assert results["state.get_user"] == f"user-{language}"
    assert results["state.get_tool_result"] is True
    assert results["state.get_messages"] == 0
    assert results["state.add_user_message"] == "ROLE_USER"
    assert results["state.add_agent_message"] == "ROLE_AGENT"
    for capability_name in FLOW_UI_CAPABILITY_NAMES:
        issued = require_json_object(results[capability_name])
        assert issued["issued"] is True, capability_name
        assert isinstance(issued["effect_id"], str) and issued["effect_id"], capability_name
        assert isinstance(issued["capability_call_id"], str) and issued["capability_call_id"]
    assert require_json_object(results["ui.render"])["kind"] == "render"
    assert require_json_object(results["ui.navigate"])["kind"] == "navigate"
    assert results["state.extract_json"] is True
    assert results["channel.send"] is True
    assert results["channel.send_with_buttons"] is True
    assert results["trace.event"] is True
    assert isinstance(results["text.summarize"], str) and results["text.summarize"].strip()
    assert (
        isinstance(results["text.format_markdown"], str) and results["text.format_markdown"].strip()
    )
    assert (
        isinstance(results["voice.synthesize_speech"], str) and results["voice.synthesize_speech"]
    )
    assert (
        isinstance(results["voice.transcribe_audio"], str)
        and results["voice.transcribe_audio"].strip()
    )


async def test_runs_interrupt_platform_capability(
    language: CapabilityLanguage,
    sandbox_services: Mapping[str, str],
    sdk_manifest: CapabilityManifest,
    sdk_actor: SandboxActor,
) -> None:
    source = CodeValidationRequest(
        kind="node",
        language=language,
        code=interrupt_capability_code(language),
        wall_time_limit_seconds=30,
        sandbox=sandbox_policy(30),
        context=sdk_actor.context(),
        capability_manifest=sdk_manifest,
    )
    request = await publish_function(source, args={}, state={})
    async with AsyncClient(timeout=60.0) as client:
        response = await client.post(
            f"{sandbox_services['sandbox']}{SANDBOX_EXEC_PATH}",
            json=request.model_dump(mode="json"),
            headers=sdk_actor.correlation_headers,
        )
    response.raise_for_status()
    body = response.json()
    assert body["status"] == "interrupted", body
    assert body["interrupt"]["kind"] == "user_message"
    assert body["interrupt"]["body"]["question"] == "Need input"


async def test_calls_tools_written_in_every_language(
    language: CapabilityLanguage,
    cross_language_tools: tuple[EditorCode, dict[str, str]],
) -> None:
    editor, ids = cross_language_tools
    output_state = await editor.run(cross_language_tool_code(language), state={"tool_ids": ids})
    results = require_json_object(output_state["cross_language_results"])
    assert set(results) == set(CAPABILITY_LANGUAGES)
    for tool_language in CAPABILITY_LANGUAGES:
        assert results[tool_language] == {
            "tool_language": tool_language,
            "value": tool_language,
        }
        assert output_state[f"tool_{tool_language}_seen"] == tool_language
