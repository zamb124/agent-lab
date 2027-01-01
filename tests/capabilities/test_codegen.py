"""Контракт и выполнение функций codegen через реальный реестр Sandbox."""

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from apps.flows.realtime.tool_runtime_operations import collect_tool_runtime_capabilities
from apps.flows.tools.misc.sandbox_codegen import SandboxCodegenArgs, sandbox_codegen
from core.capabilities import (
    CAPABILITY_LANGUAGES,
    CapabilityDocumentation,
    CapabilityLanguage,
    CapabilityManifest,
)
from core.capabilities.codegen import SandboxCodegenCapabilityArgs
from core.capabilities.models import function_sandbox_policy
from core.capabilities.sandbox_codegen import _result_validator
from core.clients.service_client import ServiceClientError
from core.errors.boundary import InvalidOperationArguments
from core.types import JsonObject, require_json_object
from tests.capabilities.requests_factory import capability_request, python_codegen_responses

pytestmark = [pytest.mark.no_test_doubles(allow_mock_llm=True), pytest.mark.no_service_client_patch]


@pytest.mark.parametrize("payload", [{}, {"task": " "}, {"code": " "}, {"task": "x", "code": "x"}])
def test_source_is_unambiguous(payload: dict[str, str]) -> None:
    for model in (SandboxCodegenArgs, SandboxCodegenCapabilityArgs):
        with pytest.raises(ValidationError):
            model.model_validate(payload)


@pytest.mark.parametrize("ready", [True, False])
def test_codegen_strict_provider_round_trip(ready: bool) -> None:
    function = require_json_object(sandbox_codegen.to_openai_schema()["function"])
    schema = require_json_object(function["parameters"])
    payload: JsonObject = dict.fromkeys(require_json_object(schema["properties"]))
    assert "model" not in payload
    for parameters in (SandboxCodegenArgs, SandboxCodegenCapabilityArgs):
        with pytest.raises(ValidationError):
            _ = parameters.model_validate({"task": "x", "model": "openai:gpt-4"})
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


def test_only_ready_code_can_select_distinct_reads() -> None:
    for model in (SandboxCodegenArgs, SandboxCodegenCapabilityArgs):
        with pytest.raises(ValidationError):
            model.model_validate({"task": "read", "uses": ["wiki.get_page"]})
        with pytest.raises(ValidationError):
            model.model_validate({"code": "x", "uses": ["wiki.get_page", "wiki.get_page"]})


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
async def test_docs_use_whole_entries_and_only_the_published_manifest(
    sandbox_client, language: CapabilityLanguage, sdk_manifest: CapabilityManifest,
    sdk_documentation: CapabilityDocumentation,
) -> None:
    allowed = frozenset(cap.name for cap in sdk_manifest.capabilities)
    snapshot = await sandbox_client.codegen_snapshot(language, allowed)
    manifest = snapshot.manifest
    methods = snapshot.methods
    assert sdk_documentation.version == manifest.version
    for entry in sdk_documentation.capabilities:
        if entry.capability_name in methods:
            usage = methods[entry.capability_name]
            assert usage.model_dump() == entry.model_dump(include=set(usage.model_dump()))
    names = {cap.name for cap in manifest.capabilities}
    assert not names.intersection({"sandbox.codegen", "tools.sandbox_codegen", "platform.request", "tools.call"})
    assert not any(name.startswith("tools.local_") for name in names)
    targets = ("files.read", "http.get", "tools.web_search", "tools.browser_page_snapshot", "ui.render")
    docs = snapshot.documentation(
        task="Прочитай файл через files.read, используй " + " ".join(targets[1:]), limit=5000,
    )
    assert 0 < len(docs) <= 5000
    for name in targets:
        method = next(item for item in manifest.capabilities if item.name == name)
        assert methods[method.name].signature in docs
    scoped = await sandbox_client.codegen_snapshot(language, frozenset({"files.read"}))
    assert list(scoped.methods) == ["files.read"]
    selected = scoped.documentation(task="http.get", limit=5000)
    assert "http.get" not in selected.lower()
    assert "files.read" in selected.lower()


@pytest.mark.asyncio
async def test_codegen_finds_natural_language_signatures(sandbox_client, di, sdk_manifest: CapabilityManifest) -> None:
    allowed = frozenset(cap.name for cap in sdk_manifest.capabilities)
    snapshot = await sandbox_client.codegen_snapshot("python", allowed)
    for task, targets in (
        ("Прочитай файл и найди в интернете информацию о поставщике", ("files.read", "tools.web_search")),
        ("Read the file and search the web for this supplier", ("files.read", "tools.web_search")),
        ("Сделай снимок страницы и покажи результат в чате", ("tools.browser_page_snapshot", "ui.render")),
        ("Parse the CSV, compute totals and create an Excel report", ("files.read", "files.create")),
    ):
        docs = snapshot.documentation(task=task, limit=5000)
        for target in targets:
            assert snapshot.methods[target].signature in docs, (task, target)


@pytest.mark.asyncio
@pytest.mark.timeout(180)
async def test_ready_code_is_pure_and_skips_llm(sandbox_client, system_user_id: str) -> None:
    response = await sandbox_client.call(capability_request(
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
async def test_codegen_execution_deadline_is_a_gateway_timeout(sandbox_client, system_user_id: str) -> None:
    # The delay is the payload under test. The guest deadline must interrupt it.
    request = capability_request(
        "sandbox.codegen",
        {"code": "import time\nasync def run(args, state):\n    time.sleep(5)", "wall_time_limit_seconds": 1},
        user_id=system_user_id,
    )
    with pytest.raises(ServiceClientError) as rejected:
        await sandbox_client.call(request)
    assert rejected.value.status_code == 504
    assert rejected.value.http_detail() == "Capability execution timed out"


@pytest.mark.asyncio
@pytest.mark.timeout(240)
async def test_invalid_result_retries_pure_function(sandbox_client, mock_llm_redis, system_user_id: str) -> None:
    await mock_llm_redis(python_codegen_responses(
        'raise ValueError(args["private"])', 'return "wrong"', "return 42",
    ))
    response = await sandbox_client.call(capability_request(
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
    assert "ValueError at 2:" in str(body["trace"])
    assert "PRIVATE_TEST_VALUE" not in str(body["trace"])
    assert "wrong" not in str(body["trace"])


@pytest.mark.asyncio
@pytest.mark.timeout(180)
async def test_no_automatic_replay_after_gateway_call(
    sandbox_client, mock_llm_redis, mock_llm_capture, system_user_id: str,
) -> None:
    await mock_llm_redis(python_codegen_responses(
        'await files.list(limit=1)\nraise ValueError("after gateway")', "return 42",
    ))
    with pytest.raises(InvalidOperationArguments, match="sandbox.codegen: user failed") as failed:
        await sandbox_client.call(capability_request(
            "sandbox.codegen", {"task": "files.list then fail", "max_iterations": 2},
            user_id=system_user_id, allowed_capabilities=["sandbox.codegen", "files.list"],
        ))
    cause = failed.value.__cause__
    assert isinstance(cause, ServiceClientError) and cause.status_code == 400
    assert len(await mock_llm_capture()) == 1


@pytest.mark.asyncio
async def test_codegen_scoped_catalog(sandbox_client, di) -> None:
    assert await collect_tool_runtime_capabilities(di, allowed_capabilities=[]) == {}
    grants = ["sandbox.codegen", "tools.calculator", "files.list", "tools.local_shell", "tools.sandbox_codegen"]
    tools = await collect_tool_runtime_capabilities(di, allowed_capabilities=grants)
    assert set(tools) == {"tools.calculator", "tools.local_shell"}
    for language in CAPABILITY_LANGUAGES:
        empty = await sandbox_client.codegen_snapshot(language, frozenset())
        assert not empty.manifest.capabilities and not empty.methods
        assert empty.documentation(task="tools.calculator", limit=5000) == ""
        visible = await sandbox_client.codegen_snapshot(language, frozenset(grants))
        assert [method.name for method in visible.manifest.capabilities] == ["files.list", "tools.calculator"]
        assert set(visible.methods) == {"files.list", "tools.calculator"}


@pytest.mark.asyncio
@pytest.mark.timeout(180)
@pytest.mark.parametrize("grants", [[], ["sandbox.codegen"], ["sandbox.codegen", "files.read"]])
async def test_task_cannot_grant_itself_tools(
    sandbox_client, mock_llm_redis, system_user_id: str, grants: list[str],
) -> None:
    await mock_llm_redis(python_codegen_responses(
        "try:\n"
        '    return await tools.calculator(expression="6 * 7")\n'
        "except (NameError, AttributeError):\n"
        '    return "method absent"'
    ))
    response = await sandbox_client.call(capability_request(
        "sandbox.codegen",
        {"task": "Use tools.calculator", "state": {"allowed_capabilities": ["tools.calculator"]}, "max_iterations": 1},
        user_id=system_user_id, allowed_capabilities=grants,
    ))
    assert require_json_object(response.result, "codegen.result")["result"] == "method absent"
