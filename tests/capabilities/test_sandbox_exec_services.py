"""Интеграция sandbox services без monkeypatch."""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest

from apps.flows.tools.builtin_catalog import builtin_tools
from apps.flows.tools.builtin_specs import builtin_tool_ids
from core.capabilities import (
    CAPABILITY_LANGUAGES,
    CapabilityLanguage,
    CapabilityManifest,
    CodeExecutionKind,
    CodeValidationRequest,
)
from core.capabilities.models import SANDBOX_EXEC_PATH, CodeExecutionResponse
from core.types import JsonObject, require_json_object
from tests.capabilities.capability_language_helpers import (
    documented_tool_names,
    required_sdk_names,
)
from tests.fixtures.clients import ServiceClients
from tests.fixtures.sandbox import sandbox_policy
from tests.flows.fixtures.editor import EditorCode
from tests.sandbox.publication import SandboxActor, publish_function, validate_function

pytestmark = pytest.mark.timeout(600)
BUNDLES_ROOT = Path(__file__).resolve().parents[2] / "apps" / "flows" / "bundles"

@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
def test_builtin_ids_match_the_executable_catalog() -> None:
    assert builtin_tool_ids() == builtin_tools().keys()


async def _execute(
    clients: ServiceClients,
    actor: SandboxActor,
    language: CapabilityLanguage,
    code: str,
    *,
    entrypoint: str | None = None,
    kind: CodeExecutionKind = "node",
    args: JsonObject | None = None,
    state: JsonObject | None = None,
    timeout: float = 30.0,
) -> CodeExecutionResponse:
    source = _validation_request(actor, language, code, entrypoint=entrypoint, kind=kind)
    request = await publish_function(source, args=args or {"x": 41}, state=state or {}, actor=actor)
    async with clients.open("sandbox", actor.correlation_headers, timeout=timeout) as client:
        response = await client.post(SANDBOX_EXEC_PATH, json=request.model_dump(mode="json"))
        response.raise_for_status()
        return CodeExecutionResponse.model_validate_json(response.content, strict=True)


def _validation_request(
    actor: SandboxActor,
    language: CapabilityLanguage,
    code: str,
    *,
    entrypoint: str | None = None,
    kind: CodeExecutionKind = "node",
) -> CodeValidationRequest:
    wall_time_limit_seconds = 30
    return CodeValidationRequest(
        kind=kind,
        language=language,
        code=code,
        entrypoint=entrypoint,
        wall_time_limit_seconds=wall_time_limit_seconds,
        sandbox=sandbox_policy(wall_time_limit_seconds),
        context=actor.context(),
        capability_manifest=CapabilityManifest(version="test", capabilities=[]),
    )


def _walk_inline_code_tools(value: object) -> list[dict[str, object]]:
    found: list[dict[str, object]] = []
    if isinstance(value, dict):
        if isinstance(value.get("tool_id"), str) and isinstance(value.get("code"), str):
            found.append(value)
        for child in value.values():
            found.extend(_walk_inline_code_tools(child))
    elif isinstance(value, list):
        for child in value:
            found.extend(_walk_inline_code_tools(child))
    return found


def _bundle_inline_code_tools(*relative_paths: str) -> dict[str, dict[str, object]]:
    tools: dict[str, dict[str, object]] = {}
    for relative_path in relative_paths:
        payload = json.loads((BUNDLES_ROOT / relative_path).read_text(encoding="utf-8"))
        for tool in _walk_inline_code_tools(payload):
            tool_id = tool.get("tool_id")
            if isinstance(tool_id, str):
                tools[tool_id] = tool
    return tools


_BUNDLE_INPUTS: dict[str, JsonObject] = {
    "format_greeting": {"name": "Ada", "style": "formal"},
    "react_profile_card_js": {"name": "Ada", "role": "admin"},
    "react_priority_summary_ts": {"topic": "Billing", "priority": 9},
    "react_order_score_go": {"amount": 1500},
    "react_status_card_csharp": {"status": "open"},
    "graph_extract_topic_python": {"text": "hello graph route"},
    "graph_route_note_js": {"note": "custom note"},
    "graph_escalation_hint_ts": {"severity": 9},
    "graph_order_reference_go": {"number": "42"},
    "graph_reply_footer_csharp": {"channel": "chat"},
}


@pytest.fixture(scope="session")
def bundle_tools() -> dict[str, dict[str, object]]:
    tools = _bundle_inline_code_tools("example_react/nodes.json", "example_graph/flow.json")
    assert tools.keys() == _BUNDLE_INPUTS.keys()
    return tools


@pytest.mark.asyncio
@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
async def test_capability_manifest_and_docs_are_served_by_gateway(sandbox_services, service_clients: ServiceClients) -> None:
    async with service_clients.open("sandbox", timeout=30.0) as client:
        manifest_response = await client.get(
            f"{sandbox_services['sandbox']}/sandbox/api/v1/capabilities/manifest",
            headers={"X-Request-Id": "test-request-id", "X-Trace-Id": "test-trace-id"},
        )
        manifest_response.raise_for_status()
        manifest = manifest_response.json()
        assert manifest["version"] == "capabilities.v1"
        capability_names = {item["name"] for item in manifest["capabilities"]}
        tool_manifest_response = await client.get(
            f"{sandbox_services['flows']}/flows/api/v1/tool-runtime/manifest",
            headers={"X-Request-Id": "test-request-id", "X-Trace-Id": "test-trace-id"},
        )
        tool_manifest_response.raise_for_status()
        tool_capability_names = {
            item["name"] for item in tool_manifest_response.json()["capabilities"]
        }
        builtin_tool_capability_names = documented_tool_names()
        # Parallel-safe контракт: manifest и docs — два снапшота в разные моменты
        # времени; эфемерные тулы параллельных тестов
        # появляются/исчезают между запросами. Сравниваем только стабильный набор.
        stable_capability_names = required_sdk_names()
        assert capability_names >= stable_capability_names
        assert tool_capability_names >= builtin_tool_capability_names
        by_name = {cap["name"]: cap for cap in manifest["capabilities"]}
        assert len(by_name) == len(manifest["capabilities"])
        assert {name for name in by_name if name.startswith("tools.")} == builtin_tool_capability_names
        for cap in manifest["capabilities"]:
            key = cap.get("tool_id")
            if key and f"tools.{key}" in builtin_tool_capability_names:
                alias = by_name[f"tools.{key}"]
                assert alias["input_schema"] == cap["input_schema"]
                assert alias["output_schema"] == cap["output_schema"]
                assert alias["sdk_namespace"] == "tools"
                assert alias.get("tool_id") is None
        assert "tools.call" not in capability_names
        assert "tools.call_builtin" not in capability_names

        for language in CAPABILITY_LANGUAGES:
            docs_response = await client.get(
                f"{sandbox_services['sandbox']}/sandbox/api/v1/capabilities/documentation",
                params={"language": language},
                headers={"X-Request-Id": "test-request-id", "X-Trace-Id": "test-trace-id"},
            )
            docs_response.raise_for_status()
            docs_payload = docs_response.json()
            markdown = docs_payload["markdown"]
            assert "Capability API" in markdown
            assert f"Language: `{language}`" in markdown
            assert "### Parameters" in markdown
            assert "### Returns" in markdown
            assert "Input JSON Schema" in markdown
            assert "Output JSON Schema" in markdown
            for capability_name in stable_capability_names:
                assert f"## `{capability_name}`" in markdown
            capability_docs = {
                item["capability_name"]: item
                for item in docs_payload["capabilities"]
            }
            namespace_docs = {item["name"]: item for item in docs_payload["namespaces"]}
            assert capability_docs.keys() >= stable_capability_names
            assert "files" in namespace_docs
            assert "tools" in namespace_docs
            assert "flow_state" in namespace_docs
            files_create = capability_docs["files.create"]
            assert {field["path"] for field in files_create["input_fields"]} >= {
                "content",
                "original_name",
                "content_mode",
            }
            assert "content_mode" in files_create["documentation"]
            assert files_create["signature"]
            assert files_create["insert_text"]
            if language == "go":
                assert "func run(args map[string]any, state map[string]any) (any, error)" in markdown
                assert "tools.Calculator(" in markdown
                assert "files.Create(" in markdown
                assert "http.Request(" in markdown
                assert files_create["label"] == "files.Create"
                assert "files.Create(map[string]any" in files_create["insert_text"]
            elif language == "csharp":
                assert "async Task<object?> run(Dictionary<string, object?> args, Dictionary<string, object?> state)" in markdown
                assert "await tools.Calculator(" in markdown
                assert "await files.Create(" in markdown
                assert "await http.Request(" in markdown
                assert files_create["label"] == "files.Create"
                assert "await files.Create(new Dictionary<string, object?>" in files_create["insert_text"]
            elif language == "python":
                assert "async def run(args, state):" in markdown
                assert "await tools.calculator(" in markdown
                assert "await files.create(" in markdown
                assert "await http.request(" in markdown
                assert files_create["label"] == "files.create"
                assert "await files.create(" in files_create["insert_text"]
            else:
                assert "async function run(args, state)" in markdown
                assert "export async function" not in markdown
                assert "await tools.calculator(" in markdown
                assert "await files.create(" in markdown
                assert "await http.request(" in markdown
                assert files_create["label"] == "files.create"
                assert "await files.create({" in files_create["insert_text"]


def _increment_program(language: CapabilityLanguage, name: str, key: str) -> str:
    """Each SDK writes to state and reads back a value, including typed TypeScript."""
    if language == "python":
        return f"""async def {name}(args, state):
    state['{key}'] = args['x'] + 1
    return {{'ok': state['{key}']}}
"""
    if language in {"javascript", "typescript"}:
        args = "args: {x: number}, state: Record<string, unknown>" if language == "typescript" else "args, state"
        return f"""async function {name}({args}) {{
  state.{key} = args.x + 1;
  return {{ok: state.{key}}};
}}
"""
    if language == "go":
        return f"""package main

func {name}(args map[string]any, state map[string]any) (any, error) {{
    state["{key}"] = args["x"].(float64) + 1
    return map[string]any{{"ok": state["{key}"]}}, nil
}}
"""
    if language == "csharp":
        return f"""using System.Collections.Generic;
using System.Threading.Tasks;

Task<object?> {name}(Dictionary<string, object?> args, Dictionary<string, object?> state)
{{
    state["{key}"] = System.Convert.ToInt64(args["x"]) + 1;
    return Task.FromResult<object?>(new Dictionary<string, object?> {{ ["ok"] = state["{key}"] }});
}}
"""
    raise AssertionError(language)


@pytest.mark.asyncio
@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.parametrize("entrypoint", [None, "calculate"], ids=["default", "custom"])
async def test_runner_executes_real_code(
    sdk_actor: SandboxActor, service_clients: ServiceClients, language: CapabilityLanguage, entrypoint: str | None,
) -> None:
    key = "value" if entrypoint else "x"
    name = entrypoint or "run"
    if language in {"go", "csharp"}:
        name = name.capitalize()
    code = _increment_program(language, name, key)
    body = await _execute(service_clients, sdk_actor, language, code, entrypoint=name if entrypoint else None, timeout=60.0)
    assert body.status == "completed", body.error
    assert body.result == {"ok": 42}
    assert body.state == {key: 42}


_VALIDATION_CASES = [
    ("python", """raise RuntimeError('must not run during validation')

async def run(args, state):
    return {'ok': True}
"""),
    ("javascript", """throw new Error('must not run during validation');

async function run(args, state) {
  return {ok: true};
}
"""),
    ("typescript", """type Args = { ok: boolean };
async function run(args: Args, state: Record<string, unknown>) {
  return {ok: args.ok};
}
"""),
    ("go", """package main

func Run(args map[string]any, state map[string]any) (any, error) {
    return map[string]any{"ok": true}, nil
}
"""),
    ("csharp", """using System.Collections.Generic;
using System.Threading.Tasks;

Task<object?> Run(Dictionary<string, object?> args, Dictionary<string, object?> state)
{
    return Task.FromResult<object?>(new Dictionary<string, object?> { ["ok"] = true });
}
"""),
]


@pytest.mark.asyncio
@pytest.mark.usefixtures("sandbox_service")
@pytest.mark.parametrize(("language", "code"), _VALIDATION_CASES, ids=[case[0] for case in _VALIDATION_CASES])
async def test_runners_validate_code_without_user_execution(sdk_actor: SandboxActor, language: CapabilityLanguage, code: str) -> None:
    publication = await validate_function(_validation_request(sdk_actor, language, code))
    assert publication.valid and publication.error is None, (language, publication.error)
    assert publication.program_id is not None


@pytest.mark.asyncio
@pytest.mark.usefixtures("sandbox_service")
async def test_invalid_typescript_is_rejected_at_build_time(sdk_actor: SandboxActor) -> None:
    rejected = await validate_function(_validation_request(sdk_actor, "typescript", "async function run(args: {x: number}) {\n"))
    assert not rejected.valid and rejected.program_id is None
    assert rejected.error is not None
    assert rejected.error.service == "sandbox"
    assert rejected.error.stage == "build"


@pytest.mark.asyncio
@pytest.mark.sandbox_vm
async def test_flows_code_validate_go_uses_sandbox_runner(
    flows_client_http,
    auth_headers_system,
) -> None:
    response = await flows_client_http.post(
        "/flows/api/v1/code/validate",
        json={
            "language": "go",
            "node_type": "code",
            "code": (
                "package main\n\n"
                "func ScoreOrder(args map[string]any, state map[string]any) (any, error) {\n"
                "    amount := 0.0\n"
                "    if raw, ok := args[\"amount\"].(float64); ok {\n"
                "        amount = raw\n"
                "    }\n"
                "    tier := \"standard\"\n"
                "    if amount >= 10000 {\n"
                "        tier = \"enterprise\"\n"
                "    } else if amount >= 1000 {\n"
                "        tier = \"priority\"\n"
                "    }\n"
                "    state[\"react_order_tier\"] = tier\n"
                "    return map[string]any{\"language\": \"go\", \"amount\": amount, \"tier\": tier}, nil\n"
                "}\n"
            ),
        },
        headers=auth_headers_system,
        timeout=120.0,
    )
    response.raise_for_status()
    body = response.json()
    assert body["valid"] is True, body
    assert body["service"] is None
    assert body["exception_type"] is None


@pytest.mark.asyncio
async def test_python_runner_does_not_evaluate_annotations_at_load(sdk_actor: SandboxActor, service_clients: ServiceClients) -> None:
    body = await _execute(service_clients, sdk_actor, "python",
        "async def calculate(args: MissingArgsAlias, state) -> JsonDict:\n"
        "    state['value'] = args['x'] + 1\n"
        "    return {'ok': state['value']}\n",
    )
    assert body.status == "completed", body
    assert body.result == {"ok": 42}
    assert body.state == {"value": 42}


@pytest.mark.asyncio
async def test_python_runner_accepts_future_annotations_import(sdk_actor: SandboxActor, service_clients: ServiceClients) -> None:
    body = await _execute(service_clients, sdk_actor, "python",
        "from __future__ import annotations\n\n"
        "from typing import Any\n\n"
        "async def run(args: dict[str, Any], state: Any):\n"
        "    state['value'] = args['x'] + 1\n"
        "    return {'ok': state['value']}\n",
    )
    assert body.status == "completed", body
    assert body.result == {"ok": 42}
    assert body.state == {"value": 42}


@pytest.mark.asyncio
async def test_python_state_supports_attribute_access_and_dict_protocol(sdk_actor: SandboxActor, service_clients: ServiceClients) -> None:
    """Контракт state в Python sandbox: state.session_id (чтение), state.new_field = ... (запись
    произвольного поля) и dict-протокол (state["key"], state.get) работают на одном объекте."""
    body = await _execute(service_clients, sdk_actor, "python",
        "async def run(args, state):\n"
        "    sid = state.session_id\n"
        "    state.reply_text = 'sid: ' + sid\n"
        "    state['bracket_written'] = state.get('session_id')\n"
        "    return {'sid': sid, 'same_object': state['reply_text'] == state.reply_text}\n",
        state={"session_id": sdk_actor.unique_id},
    )
    assert body.status == "completed", body
    assert body.result == {"sid": sdk_actor.unique_id, "same_object": True}
    assert body.state == {
        "session_id": sdk_actor.unique_id,
        "reply_text": f"sid: {sdk_actor.unique_id}",
        "bracket_written": sdk_actor.unique_id,
    }


@pytest.mark.asyncio
async def test_python_state_missing_attribute_raises_attribute_error(sdk_actor: SandboxActor, service_clients: ServiceClients) -> None:
    """Чтение отсутствующего поля state — AttributeError на stage user (Zero-Guess, без тихого None)."""
    body = await _execute(service_clients, sdk_actor, "python",
        "async def run(args, state):\n"
        "    return state.absent_field\n",
        state={"session_id": sdk_actor.unique_id},
    )
    assert body.status == "failed", body
    assert body.error is not None
    assert body.error.exception_type == "AttributeError"
    assert body.error.stage == "user"
    assert "absent_field" in body.error.message


@pytest.mark.asyncio
@pytest.mark.parametrize("tool_id", sorted(_BUNDLE_INPUTS))
async def test_example_bundles_inline_code_tools_execute_on_declared_languages(
    sdk_actor: SandboxActor, service_clients: ServiceClients,
    bundle_tools: dict[str, dict[str, object]], tool_id: str,
) -> None:
    tool = bundle_tools[tool_id]
    language = tool.get("language")
    code = tool.get("code")
    assert language in CAPABILITY_LANGUAGES
    assert isinstance(code, str)
    body = await _execute(
        service_clients, sdk_actor, cast(CapabilityLanguage, language), code,
        kind="tool", args=_BUNDLE_INPUTS[tool_id], timeout=120.0,
        state={"content": "hello from bundle", "route": "general", "user_name": "Ada"},
    )
    assert body.status == "completed", {tool_id: body}
    if tool_id != "format_greeting":
        assert require_json_object(body.result)["language"] == language


@pytest.mark.asyncio
@pytest.mark.parametrize(("language", "code", "line"), [
    ("python", "async def run(args, state):\n    raise ValueError('boom from sdk')\n", 2),
    ("javascript", "async function run() { throw new Error('boom from sdk'); }", 1),
    ("typescript", "async function run(): Promise<never> { throw new Error('boom from sdk'); }", 1),
    ("go", 'package main\nfunc Run(args, state map[string]any) (any, error) { panic("boom from sdk") }', 2),
    (
        "csharp",
        'using System;\nusing System.Collections.Generic;\nusing System.Threading.Tasks;\n'
        'Task<object?> Run(Dictionary<string, object?> args, Dictionary<string, object?> state) '
        '{ throw new Exception("boom from sdk"); }',
        4,
    ),
])
async def test_runner_failure_contains_positions_and_correlation_ids(
    sdk_actor: SandboxActor, service_clients: ServiceClients, language: CapabilityLanguage, code: str, line: int,
) -> None:
    body = await _execute(service_clients, sdk_actor, language, code)
    assert body.status == "failed"
    assert body.error is not None
    assert body.error.stage == "user"
    assert body.error.message == "boom from sdk"
    assert body.error.request_id == sdk_actor.request_id
    assert body.error.trace_id == sdk_actor.trace_id
    diagnostic = body.error.diagnostic
    assert diagnostic is not None
    assert diagnostic.source.language == language
    frame = next(f for f in diagnostic.frames if f.scope == "user")
    assert frame.function.lower() == "run"
    pos = frame.location
    assert pos.kind != "unavailable", diagnostic
    assert (pos.line if pos.kind == "line" else pos.start[0]) == line, diagnostic


@pytest.mark.asyncio
@pytest.mark.parametrize(("language", "code", "kind"), [
    ("javascript", "function run() { throw 'plain'; }", "thrown_value"),
    ("typescript", "function run(): never { throw {message:'not an Error'}; }", "thrown_value"),
    ("go", 'import "errors"\nfunc Run(args, state map[string]any) (any,error) { return nil,errors.New("ordinary") }',
     "returned_error"),
])
async def test_failure_without_native_stack_never_invents_a_line(
    sdk_actor: SandboxActor, service_clients: ServiceClients, language: CapabilityLanguage, code: str, kind: str,
) -> None:
    result = await _execute(service_clients, sdk_actor, language, code)
    assert result.error and result.error.stage == "user", result
    diagnostic = result.error.diagnostic
    assert diagnostic and diagnostic.kind == kind
    assert diagnostic.reason == "no_stack" and not diagnostic.frames


@pytest.mark.asyncio
@pytest.mark.parametrize(("language", "code", "cause_line"), [
    ("python", "def run(args, state):\n    try:\n        raise ValueError('token=hidden')\n"
               "    except Exception as exc:\n        raise RuntimeError('outer') from exc", 3),
    ("javascript", "function run() {\n  const cause = new TypeError('token=hidden');\n"
                   "  throw new Error('outer', {cause});\n}", 2),
    ("typescript", "function run(): never {\n  const cause = new TypeError('token=hidden');\n"
                   "  throw new Error('outer', {cause});\n}", 2),
    ("csharp", "using System;\nusing System.Collections.Generic;\nusing System.Threading.Tasks;\n"
               "Task<object?> Run(Dictionary<string,object?> args, Dictionary<string,object?> state) {\n"
               "    try { throw new ArgumentException(\"token=hidden\"); }\n"
               "    catch (Exception ex) { throw new Exception(\"outer\", ex); }\n}", 5),
])
async def test_nested_exception_keeps_distinct_frames_without_secret_values(
    sdk_actor: SandboxActor, service_clients: ServiceClients, language: CapabilityLanguage, code: str, cause_line: int,
) -> None:
    result = await _execute(service_clients, sdk_actor, language, code)
    assert result.error and result.error.message == "outer", result
    diag = result.error.diagnostic
    assert diag and len(diag.causes) == 1 and not diag.truncated
    assert diag.causes[0].parent is None and diag.causes[0].message == "•••"
    assert "hidden" not in result.model_dump_json()
    assert diag.frames[0].location != diag.causes[0].frames[0].location
    loc = diag.causes[0].frames[0].location
    assert loc.kind != "unavailable"
    assert (loc.line if loc.kind == "line" else loc.start[0]) == cause_line


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["javascript", "typescript"])
async def test_module_evaluation_precedes_invocation_and_has_a_location(
    sdk_actor: SandboxActor, service_clients: ServiceClients, language: CapabilityLanguage,
) -> None:
    code = "const flag = true;\nif (flag) throw new Error('module');\nfunction run() { return 42; }"
    result = await _execute(service_clients, sdk_actor, language, code)
    assert result.error and result.error.message == "module", result
    diag = result.error.diagnostic
    assert diag and diag.frames[0].scope == "user"
    loc = diag.frames[0].location
    assert loc.kind != "unavailable"
    assert (loc.line if loc.kind == "line" else loc.start[0]) == 2


_CALCULATOR_CASES = [
    (
        "python",
        "async def compute(args, state):\n"
        "    result = await tools.calculator(expression=\"6*7\")\n"
        "    state[\"calc\"] = result\n"
        "    return {\"calc\": result}\n",
    ),
    (
        "javascript",
        "async function compute(args, state) {\n"
        "  const result = await tools.calculator({expression: \"6*7\"});\n"
        "  state.calc = result;\n"
        "  return {calc: result};\n"
        "}\n",
    ),
    (
        "typescript",
        "async function compute(args: Record<string, unknown>, state: Record<string, unknown>) {\n"
        "  const result = await tools.calculator({expression: \"6*7\"});\n"
        "  state.calc = result;\n"
        "  return {calc: result};\n"
        "}\n",
    ),
    (
        "go",
        "package main\n\n"
        "func Compute(args map[string]any, state map[string]any) (any, error) {\n"
        "    result, err := tools.Calculator(map[string]any{\"expression\": \"6*7\"})\n"
        "    if err != nil {\n"
        "        return nil, err\n"
        "    }\n"
        "    state[\"calc\"] = result\n"
        "    return map[string]any{\"calc\": result}, nil\n"
        "}\n",
    ),
    (
        "csharp",
        "using System.Collections.Generic;\n"
        "using System.Threading.Tasks;\n\n"
        "async Task<object?> Compute(Dictionary<string, object?> args, Dictionary<string, object?> state)\n"
        "{\n"
        "    var result = await tools.Calculator(new Dictionary<string, object?> { [\"expression\"] = \"6*7\" });\n"
        "    state[\"calc\"] = result;\n"
        "    return new Dictionary<string, object?> { [\"calc\"] = result };\n"
        "}\n",
    ),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("language", "code"), _CALCULATOR_CASES, ids=[case[0] for case in _CALCULATOR_CASES])
async def test_all_languages_call_platform_tool_capability_through_public_sdk(
    editor_code: EditorCode, language: CapabilityLanguage, code: str,
) -> None:
    state = await editor_code.run(code)
    result = state["calc"]
    assert isinstance(result, str) and "42" in result


@pytest.mark.asyncio
@pytest.mark.sandbox_vm(slots=2)
async def test_go_code_node_calls_python_and_javascript_tools(
    flows_client_http, frontend_di, unique_id: str,
) -> None:
    editor = await EditorCode.isolated(flows_client_http, frontend_di, "go", unique_id=unique_id)
    python_tool_id = f"py_tool_{unique_id}"
    javascript_tool_id = f"js_tool_{unique_id}"
    tool_payloads: list[dict[str, object]] = [
        {
            "tool_id": python_tool_id,
            "title": "Python multiplier",
            "description": "Test Python tool called from Go node through public tools SDK.",
            "language": "python",
            "code": (
                "async def multiply_python(args, state):\n"
                "    value = int(args['value'])\n"
                "    state['python_tool_value'] = value\n"
                "    return {'language': 'python', 'value': value * 2}\n"
            ),
            "parameters_schema": {
                "type": "object",
                "properties": {"value": {"type": "integer"}},
                "required": ["value"],
            },
        },
        {
            "tool_id": javascript_tool_id,
            "title": "JavaScript adder",
            "description": "Test JavaScript tool called from Go node through public tools SDK.",
            "language": "javascript",
            "code": (
                "async function addJavascript(args, state) {\n"
                "  const value = Number(args.value);\n"
                "  state.javascript_tool_value = value;\n"
                "  return {language: 'javascript', value: value + 5};\n"
                "}\n"
            ),
            "parameters_schema": {
                "type": "object",
                "properties": {"value": {"type": "integer"}},
                "required": ["value"],
            },
        },
    ]

    await editor.register_tools(tool_payloads)
    go_code = f'''
package main

func Combine(args map[string]any, state map[string]any) (any, error) {{
    base := state["base"].(float64)
    pyResult, err := tools.Call("{python_tool_id}", map[string]any{{"value": base}})
    if err != nil {{
        return nil, err
    }}
    jsResult, err := tools.Call("{javascript_tool_id}", map[string]any{{"value": base}})
    if err != nil {{
        return nil, err
    }}
    state["go_node_done"] = true
    return map[string]any{{"python_result": pyResult, "javascript_result": jsResult}}, nil
}}
'''

    output_state = await editor.run(go_code, state={"base": 7})
    assert output_state["go_node_done"] is True
    assert output_state["python_tool_value"] == 7
    assert output_state["javascript_tool_value"] == 7
    assert output_state["python_result"] == {"language": "python", "value": 14}
    assert output_state["javascript_result"] == {"language": "javascript", "value": 12}
