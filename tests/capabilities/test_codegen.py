"""Контракт и выполнение функций codegen через реальный реестр Sandbox."""

import json

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from apps.flows.realtime.tool_runtime_operations import collect_tool_runtime_capabilities
from apps.flows.tools.misc.sandbox_codegen import SandboxCodegenArgs, sandbox_codegen
from apps.sandbox.capability.services.sandbox_codegen import _result_validator
from apps.sandbox.services.code import _failure_stage
from apps.sandbox.services.sdk import namespaces, sdk_binding, sdk_member_name
from core.capabilities import (
    CAPABILITY_LANGUAGES,
    CapabilityDefinition,
    CapabilityLanguage,
    CapabilityManifest,
)
from core.capabilities.codegen import SandboxCodegenCapabilityArgs
from core.capabilities.models import function_sandbox_policy
from core.types import require_json_object
from tests.capabilities.test_new_capability_handlers import _request


@pytest.mark.parametrize("payload", [{}, {"task": " "}, {"code": " "}, {"task": "x", "code": "x"}])
def test_source_is_unambiguous(payload: dict[str, str]) -> None:
    for model in (SandboxCodegenArgs, SandboxCodegenCapabilityArgs):
        with pytest.raises(ValidationError):
            model.model_validate(payload)


@pytest.mark.parametrize("ready", [True, False])
def test_codegen_strict_provider_round_trip(ready: bool) -> None:
    schema = sandbox_codegen.to_openai_schema()["function"]["parameters"]
    payload = dict.fromkeys(schema["properties"])
    payload.update(run_args='{"x":42}')
    if ready:
        payload.update(code="async def run(args, state): return args['x']")
    else:
        payload.update(task="return x", run_variables='{"unit":"kg"}')
    Draft202012Validator(schema).validate(payload)
    args = SandboxCodegenArgs.model_validate(sandbox_codegen.effective_arguments(payload))
    assert args.run_args == {"x": 42}
    assert args.language == "python"
    assert args.run_variables == (None if ready else {"unit": "kg"})
    assert args.max_iterations == 5
    with pytest.raises(ValidationError):
        SandboxCodegenArgs.model_validate({**payload, "unknown": None})


def test_codegen_sdk_names_and_partial_overrides() -> None:
    cap = CapabilityDefinition(name="files.read", title="Read", description="Read file", sdk_method="read_v2")
    assert sdk_binding(cap) == ("files", "read_v2")
    assert namespaces(CapabilityManifest(version="test", capabilities=[cap])) == {"files": {"read_v2": "files.read"}}
    assert sdk_member_name("read_v2") == "ReadV2"
    assert sdk_member_name("2d-map") == "Call2dMap"
    with pytest.raises(ValueError, match="invalid SDK method"):
        sdk_member_name("---")


@pytest.mark.parametrize(("error", "expected"), [
    (TimeoutError(), "timeout"),
    (RuntimeError("step 1: context deadline exceeded"), "timeout"),
    (FileNotFoundError(), "infrastructure"),
    (RuntimeError("node queue full"), "infrastructure"),
    (RuntimeError("step 1: guest cli exited 1: invalid code: context deadline exceeded"), "build"),
    (SyntaxError(), "build"),
])
def test_build_failure_stage(error: Exception, expected: str) -> None:
    assert _failure_stage("build", error) == expected


def test_shared_parameters_and_limits() -> None:
    tool = SandboxCodegenArgs.model_json_schema()["properties"]
    capability = SandboxCodegenCapabilityArgs.model_json_schema()["properties"]
    assert tool.keys() - capability.keys() == {"run_variables"}
    assert capability.keys() - tool.keys() == {"state", "wall_time_limit_seconds"}
    for name in tool.keys() & capability.keys():
        assert tool[name] == capability[name]
    assert function_sandbox_policy(3).limits.cpu_time_limit_seconds == 3
    assert function_sandbox_policy(120).limits.cpu_time_limit_seconds == 15


@pytest.mark.parametrize("schema", [
    '{"type":"bad"}', '{"$ref":"https://example.org/external"}',
    '{"properties":{"pattern":{"$ref":"https://example.org/nested"}}}',
    '{"$schema":"http://json-schema.org/draft-07/schema#"}',
    '{"items":{"$dynamicRef":"#other"}}', '{"pattern":"[a-z]+"}',
])
def test_untrusted_output_schema_rejected_before_execution(schema: str) -> None:
    with pytest.raises(ValueError, match="output_json_schema"):
        _result_validator(schema)


def test_schema_distinguishes_property_names_from_keywords() -> None:
    validator = _result_validator('{"properties":{"pattern":{"const":{"$ref":"literal"}}}}')
    assert validator is not None
    assert validator.is_valid({"pattern": {"$ref": "literal"}})
    assert not validator.is_valid({"pattern": "wrong"})
    with pytest.raises(ValueError, match="depth"):
        _result_validator('{"items":' * 34 + '{}' + '}' * 34)


@pytest.mark.asyncio
@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
async def test_docs_use_whole_entries_and_only_the_published_manifest(sandbox_di, language: CapabilityLanguage) -> None:
    registry = sandbox_di.capability_registry
    manifest = registry.codegen_manifest(await registry.manifest(), language)
    names = {cap.name for cap in manifest.capabilities}
    assert not names.intersection({"sandbox.codegen", "tools.sandbox_codegen", "platform.request", "tools.call"})
    assert not any(name.startswith("tools.local_") for name in names)
    targets = ("files.read", "http.get", "tools.web_search", "tools.browser_page_snapshot", "ui.render")
    docs = registry.codegen_documentation(
        manifest, language=language, task="Прочитай файл через files.read, используй " + " ".join(targets[1:]), limit=5000,
    )
    assert 0 < len(docs) <= 5000
    for name in targets:
        method = next(item for item in manifest.capabilities if item.name == name)
        assert registry._sdk_method_doc(method, language=language).signature in docs
    scoped = CapabilityManifest(version=manifest.version, capabilities=[
        cap for cap in manifest.capabilities if cap.name == "files.read"
    ])
    selected = registry.codegen_documentation(scoped, language=language, task="http.get", limit=5000)
    assert "http.get" not in selected.lower()
    assert "files.read" in selected.lower()


@pytest.mark.asyncio
async def test_codegen_finds_natural_language_signatures(sandbox_di, di) -> None:
    registry = sandbox_di.capability_registry
    tools = await collect_tool_runtime_capabilities(di)
    catalog = CapabilityManifest(
        version="capabilities.v1",
        capabilities=[*registry._static_definitions.values(), *tools.values()],
    )
    manifest = registry.codegen_manifest(catalog, "python")
    signatures = {
        cap.name: registry._sdk_method_doc(cap, language="python").signature for cap in manifest.capabilities
    }
    for task, targets in (
        ("Прочитай файл и найди в интернете информацию о поставщике", ("files.read", "tools.web_search")),
        ("Read the file and search the web for this supplier", ("files.read", "tools.web_search")),
        ("Сделай снимок страницы и покажи результат в чате", ("tools.browser_page_snapshot", "ui.render")),
        ("Parse the CSV, compute totals and create an Excel report", ("files.read", "files.create")),
    ):
        docs = registry.codegen_documentation(manifest, language="python", task=task, limit=5000)
        for target in targets:
            assert signatures[target] in docs, (task, target)


@pytest.mark.asyncio
@pytest.mark.timeout(180)
async def test_ready_code_is_pure_and_skips_llm(sandbox_di, sandbox_service, system_user_id: str) -> None:
    _ = sandbox_service
    response = await sandbox_di.capability_registry.call(_request(
        "sandbox.codegen",
        {
            "code": 'async def run(args, state):\n    return {"total": sum(args["numbers"]), "hidden": "private" in state}',
            "run_args": {"numbers": [2, 3]},
            "state": {"private": "not projected"},
            "output_json_schema": '{"type":"object","required":["total"]}',
            "wall_time_limit_seconds": 60,
        },
        user_id=system_user_id, allowed_capabilities=["sandbox.codegen"],
    ))
    body = require_json_object(response.result, "codegen.result")
    assert body["result"] == {"total": 5, "hidden": False}
    assert body["state"] == {}
    assert body["attempts"] == 1


@pytest.mark.asyncio
@pytest.mark.timeout(240)
async def test_invalid_result_retries_pure_function(sandbox_di, sandbox_service, mock_llm_redis, system_user_id: str) -> None:
    _ = sandbox_service
    await mock_llm_redis([
        {"type": "text", "content": json.dumps({"code": f"async def run(args, state):\n    {body}"})}
        for body in ('raise ValueError(args["private"])', 'return "wrong"', "return 42")
    ])
    response = await sandbox_di.capability_registry.call(_request(
        "sandbox.codegen",
        {
            "task": "return integer", "output_json_schema": '{"type":"integer"}',
            "run_args": {"private": "PRIVATE_TEST_VALUE"}, "max_iterations": 3,
        },
        user_id=system_user_id,
    ))
    body = require_json_object(response.result, "codegen.result")
    assert body["result"] == 42
    assert body["attempts"] == 3
    assert "PRIVATE_TEST_VALUE" not in str(body["trace"])
    assert "wrong" not in str(body["trace"])


@pytest.mark.asyncio
@pytest.mark.timeout(180)
async def test_no_automatic_replay_after_gateway_call(sandbox_di, sandbox_service, mock_llm_redis, system_user_id: str) -> None:
    _ = sandbox_service
    await mock_llm_redis([
        {"type": "text", "content": json.dumps({"code": code})} for code in (
            'async def run(args, state):\n    await files.list(limit=1)\n    raise ValueError("after gateway")',
            "async def run(args, state):\n    return 42",
        )
    ])
    with pytest.raises(RuntimeError, match="after gateway"):
        await sandbox_di.capability_registry.call(_request(
            "sandbox.codegen", {"task": "files.list then fail", "max_iterations": 2},
            user_id=system_user_id, allowed_capabilities=["sandbox.codegen", "files.list"],
        ))



@pytest.mark.asyncio
async def test_codegen_scoped_catalog(sandbox_di, di) -> None:
    registry = sandbox_di.capability_registry
    assert (await registry.manifest(names=frozenset())).capabilities == []
    assert await collect_tool_runtime_capabilities(di, allowed_capabilities=[]) == {}
    grants = ["sandbox.codegen", "tools.calculator", "files.list", "tools.local_shell", "tools.sandbox_codegen"]
    tools = await collect_tool_runtime_capabilities(di, allowed_capabilities=grants)
    assert set(tools) == {"tools.calculator", "tools.local_shell"}
    scoped = await registry.manifest(names=frozenset(grants))
    for language in CAPABILITY_LANGUAGES:
        visible = registry.codegen_manifest(scoped, language)
        assert [method.name for method in visible.capabilities] == ["files.list", "tools.calculator"]


@pytest.mark.asyncio
@pytest.mark.timeout(180)
@pytest.mark.parametrize("grants", [[], ["sandbox.codegen"], ["sandbox.codegen", "files.read"]])
async def test_task_cannot_grant_itself_tools(
    sandbox_di, sandbox_service, mock_llm_redis, system_user_id: str, grants: list[str],
) -> None:
    _ = sandbox_service
    code = (
        "async def run(args, state):\n"
        "    try:\n"
        '        return await tools.calculator(expression="6 * 7")\n'
        "    except (NameError, AttributeError):\n"
        '        return "method absent"'
    )
    await mock_llm_redis([{"type": "text", "content": json.dumps({"code": code})}])
    response = await sandbox_di.capability_registry.call(_request(
        "sandbox.codegen",
        {"task": "Use tools.calculator", "state": {"allowed_capabilities": ["tools.calculator"]}, "max_iterations": 1},
        user_id=system_user_id, allowed_capabilities=grants,
    ))
    assert require_json_object(response.result, "codegen.result")["result"] == "method absent"
