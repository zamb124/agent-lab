"""Сборка и повторный запуск публикации на локальном узле Kata с KVM."""

from __future__ import annotations

import asyncio
import json
from base64 import b64encode
from pathlib import Path

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.code_templates import starter_template_code
from core.capabilities import (
    CAPABILITY_LANGUAGES,
    CapabilityExecutionContext,
    CapabilityLanguage,
    CodeExecutionRequest,
    CodeValidationRequest,
    CodeValidationResponse,
    issue_execution_token,
)
from core.capabilities.models import function_sandbox_policy
from core.clients.sandbox_client import SandboxClient
from core.context.context import require_active_company, require_context, reset_context, set_context
from core.models.identity_models import User
from core.sandbox.guest.models import GuestInvokeKind, GuestLanguage, GuestRebuildRequest
from core.sandbox.guest.providers.toml import parse_sandbox_toml
from core.tracing.models import Span
from core.types import JsonObject, parse_json_object, require_json_object
from scripts.testing.sandbox_kata import LocalReplica, read_project
from tests.capabilities.capability_language_helpers import interrupt_capability_code
from tests.flows._flow_ui_session import a2a_send, text_message
from tests.sandbox.guest.http_helpers import (
    EXAMPLES_ROOT,
    code_agent_headers,
    create_code_agent_flow,
    ensure_code_agent_catalog,
    example_lua_project,
    generic_architecture,
    upload_code_agent_file,
)
from tests.sandbox.publication import signed_invocation

pytestmark = [pytest.mark.asyncio, pytest.mark.timeout(420, func_only=True)]
_EXAMPLES = Path("docs/research/sandbox")


@pytest.mark.no_test_doubles
async def test_node_and_edge_share_publication(
    flows_client_http: AsyncClient, auth_headers_system: dict[str, str], unique_id: str,
) -> None:
    flow_id = f"published_{unique_id}"
    path = "/flows/api/v1/flows/"
    function = {
        "language": "python",
        "code": (
            "def run(args, state):\n"
            "    state['visits'] = state.get('visits', 0) + 1\n"
            "    state['response'] = state['content']\n"
            "    if state['visits'] == 2 and state['content'] == 'invalid':\n"
            "        return 'false'\n"
            "    return True\n"
        ),
    }
    created = await flows_client_http.post(path, headers=auth_headers_system, json={
        "flow_id": flow_id, "name": flow_id, "entry": "start",
        "nodes": {"start": {"node_type": "code", **function}},
        "edges": [{"from_node": "start", "to_node": None, "condition": {"type": "code", **function}}],
    })
    assert created.status_code == 200, created.text
    saved = await flows_client_http.get(path + flow_id, headers=auth_headers_system)
    assert saved.status_code == 200, saved.text
    graph = parse_json_object(saved.content)
    nodes = require_json_object(graph["nodes"], "nodes")
    start = require_json_object(nodes["start"], "start")
    program_id = start["program_id"]
    assert isinstance(program_id, str) and len(program_id) == 64
    edges = graph["edges"]
    assert isinstance(edges, list) and len(edges) == 1 and isinstance(edges[0], dict)
    condition = require_json_object(edges[0]["condition"], "condition")
    assert start["code"] == condition["code"] == function["code"]
    assert condition["program_id"] == program_id
    for message in ("first", "second"):
        context_id = f"{message}-{unique_id}"
        task = await a2a_send(
            flows_client_http, flow_id=flow_id, auth_headers=auth_headers_system,
            message=text_message(context_id=context_id, text=message),
        )
        assert require_json_object(task["status"], "status")["state"] == "TASK_STATE_COMPLETED"
        response = await flows_client_http.get(
            "/flows/api/v1/tasks/state", headers=auth_headers_system,
            params={"session_id": f"{flow_id}:{context_id}"},
        )
        assert response.status_code == 200, response.text
        state = parse_json_object(response.content)
        assert state["response"] == message and state["visits"] == 1
    failed = await a2a_send(
        flows_client_http, flow_id=flow_id, auth_headers=auth_headers_system,
        message=text_message(context_id=f"invalid-{unique_id}", text="invalid"),
    )
    assert require_json_object(failed["status"], "status")["state"] == "TASK_STATE_FAILED"


def project(
    files: dict[str, bytes], user_id: str, key: str, language: str = "python"
) -> GuestRebuildRequest:
    invoke = parse_sandbox_toml(files["sandbox.toml"]).invoke
    assert invoke.kind and invoke.argv
    return GuestRebuildRequest(
        branch_id="main",
        flow_id=key,
        node_id=key,
        company_id=require_active_company().company_id,
        user_id=user_id,
        catalog_id=key,
        language=GuestLanguage(language),
        invoke_kind=GuestInvokeKind(invoke.kind),
        invoke_argv=invoke.argv,
        invoke_listen_port=invoke.listen_port,
        files={name: b64encode(raw).decode() for name, raw in files.items()},
    )


async def _publish_sdk(
    client: SandboxClient,
    language: CapabilityLanguage,
    code: str,
    context: CapabilityExecutionContext,
    *,
    entrypoint: str | None = None,
) -> CodeValidationResponse:
    request = CodeValidationRequest(
        kind="node",
        language=language,
        code=code,
        entrypoint=entrypoint,
        context=context,
        wall_time_limit_seconds=90,
        sandbox=function_sandbox_policy(90),
        capability_manifest=await client.manifest(),
    )
    result = await client.validate(request, timeout=245)
    assert result.valid and result.program_id, result.error
    return result


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.parametrize("operation", ["http.get", "flow.ask_user"])
async def test_sdk_program(
    operation: str,
    language: CapabilityLanguage,
    sandbox_client: SandboxClient,
    system_user_id: str,
    unique_id: str,
    sandbox_services: dict[str, str],
) -> None:
    _, context = signed_invocation(system_user_id, unique_id, [operation])
    code = (
        interrupt_capability_code(language)
        if operation == "flow.ask_user"
        else starter_template_code(language)
    )
    publication = await _publish_sdk(sandbox_client, language, code, context)
    url = sandbox_services["sandbox"] + "/sandbox/api/v1/capabilities/manifest"
    state: JsonObject = {"request": unique_id}
    request = publication.invocation(
        args={"url": url}, state=state, context=context, timeout_seconds=120
    )
    reply = await sandbox_client.execute(request, timeout=125)
    assert reply.error is None
    spans = await Span.list_by_flow_id_desc(unique_id, limit=30)
    runs = [
        s
        for s in spans
        if s.operation_name == "sandbox.compute" and s.attributes["sandbox.activity"] == "run"
    ]
    assert len(runs) == 1
    assert runs[0].attributes["platform.billing.resource_name"] == "sandbox:millisecond"
    if operation == "flow.ask_user":
        assert reply.status == "interrupted" and reply.result is None and reply.state == state
        assert reply.interrupt and reply.interrupt.kind == "user_message"
        assert reply.interrupt.body["question"] == "Need input"
    else:
        assert reply.status == "completed"
        assert reply.state == {"request": unique_id, "last_url": url}
        assert isinstance(reply.result, dict) and reply.result["capabilities"]


@pytest.mark.parametrize("language", ["python", "javascript", "typescript", "csharp"])
async def test_sdk_module_initializes_after_assignment(
    language: CapabilityLanguage, sandbox_client: SandboxClient, system_user_id: str, unique_id: str
) -> None:
    if language == "python":
        code = "first = variables['request']\ndef run(args, state):\n    return first\n"
    elif language == "csharp":
        code = """
using System.Collections.Generic;
using System.Threading.Tasks;

public sealed partial class UserCode
{
    [System.Runtime.CompilerServices.ModuleInitializer]
    public static void Initialize()
    {
        if (System.Console.In.Peek() != '{') throw new System.Exception("missing assignment");
    }

    Task<object?> Run(Dictionary<string, object?> args, Dictionary<string, object?> state)
        => Task.FromResult(variables["request"]);
}
"""
    else:
        code = "const first = variables.request;\nfunction run(args, state) { return first; }\n"
    _, context = signed_invocation(system_user_id, unique_id, [])
    publication = await _publish_sdk(
        sandbox_client, language, code, context, entrypoint="Run" if language == "csharp" else None
    )
    for token in (unique_id, unique_id + "-repeat"):
        call = publication.invocation(
            args={}, state={"variables": {"request": token}}, context=context, timeout_seconds=120
        )
        result = await sandbox_client.execute(call, timeout=125)
        assert result.status == "completed" and result.result == token, result.error


async def test_explicit_entrypoint_with_helpers(
    sandbox_client: SandboxClient, system_user_id: str, unique_id: str
) -> None:
    _, context = signed_invocation(system_user_id, unique_id, [])
    request = CodeValidationRequest(
        kind="node", language="python", context=context,
        code="def _require_string(value): return str(value)\nasync def run(args, state): return _require_string(args['key'])",
        wall_time_limit_seconds=90, sandbox=function_sandbox_policy(90),
        capability_manifest=await sandbox_client.manifest(),
    )
    ambiguous = await sandbox_client.validate(request, timeout=245)
    assert not ambiguous.valid and not ambiguous.program_id and ambiguous.error
    assert "entrypoint" in ambiguous.error.message
    publication = await sandbox_client.validate(request.model_copy(update={"entrypoint": "run"}), timeout=245)
    assert publication.valid and publication.program_id, publication.error
    call = publication.invocation(args={"key": unique_id}, state={}, context=context, timeout_seconds=120)
    result = await sandbox_client.execute(call, timeout=125)
    assert result.status == "completed" and result.result == unique_id, result.error


async def test_publication_and_isolation(
    sandbox_client: SandboxClient, system_user_id: str, unique_id: str
) -> None:
    files = read_project(_EXAMPLES / "programs" / "python")
    files["snapshot.txt"] = unique_id.encode()
    data = project(files, system_user_id, unique_id)
    published = await sandbox_client.rebuild(data)
    try:
        assert await sandbox_client.rebuild(data) == published
        _, ctx = signed_invocation(system_user_id, unique_id, [])
        boots: set[str] = set()
        for version, expected in [("2.5.1", True), ("3.0.0", False), ("2.5.1", True)]:
            response = await sandbox_client.execute(
                CodeExecutionRequest(
                    program_id=published.program_id,
                    context=ctx,
                    args={"version": version},
                    state={"n": 5},
                    timeout_seconds=120,
                ),
                timeout=125,
            )
            result = response.result
            assert isinstance(result, dict), response.error
            assert result["ok"] is expected and result["state"] == {"n": 5}
            assert result["routes"] == 0 and result["source"] is result["writable"] is False
            assert isinstance(result["boot"], str) and result["boot"] and result["boot"] not in boots
            boots.add(result["boot"])
        assert (await sandbox_client.status(published.sandbox_guest_id)).runtime is not None
        assert (
            len((await sandbox_client.logs(published.sandbox_guest_id, task_id=ctx.task_id)).items)
            == 3
        )
    finally:
        await sandbox_client.drop(published.sandbox_guest_id)


@pytest.mark.parametrize("example", ["interrupt_cli", "a2a_python"])
@pytest.mark.asyncio
@pytest.mark.timeout(180, func_only=True)
async def test_code_agent_catalog(
    sandbox_client: SandboxClient,
    example: str,
    unique_id: str,
    system_user_id: str,
    flows_client_http: AsyncClient,
    auth_headers_system: dict[str, str],
    di: FlowsDi,
    office_service: object,
) -> None:
    _ = office_service
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_program_{unique_id}"
    node_id = "agent"
    source = EXAMPLES_ROOT / example
    manifest = (source / "sandbox.toml").read_bytes()
    invoke = parse_sandbox_toml(manifest).invoke
    assert invoke.kind is not None and invoke.argv is not None
    await create_code_agent_flow(
        flows_client_http,
        headers,
        flow_id=flow_id,
        node_id=node_id,
        invoke_kind=invoke.kind,
        invoke_argv=invoke.argv,
        invoke_listen_port=invoke.listen_port,
    )
    catalog_id = await ensure_code_agent_catalog(
        flows_client_http, headers, flow_id=flow_id, node_id=node_id
    )
    for name in ("sandbox.toml", invoke.argv[1]):
        _ = await upload_code_agent_file(
            flows_client_http,
            headers,
            flow_id=flow_id,
            node_id=node_id,
            original_name=name,
            content=(source / name).read_bytes(),
        )
    owner = User(user_id=system_user_id, name="System Test User")
    token = set_context(require_context().model_copy(update={"user": owner}))
    try:
        files = await di.code_agent_source_service.snapshot(catalog_id=catalog_id)
    finally:
        reset_context(token)
    assert files["sandbox.toml"] == manifest
    published = await sandbox_client.rebuild(project(files, system_user_id, unique_id))
    try:
        _, ctx = signed_invocation(system_user_id, unique_id, [])
        text = f"Привет, {unique_id}"
        response = await sandbox_client.execute(
            CodeExecutionRequest(
                program_id=published.program_id,
                context=ctx,
                args={"text": text},
                timeout_seconds=120,
            ),
            timeout=125,
        )
        result = response.result
        assert isinstance(result, dict) and result["text"] == text, response.error
        if example == "interrupt_cli":
            assert result["interrupt"] == {"kind": "user_message", "question": text}
    finally:
        await sandbox_client.drop(published.sandbox_guest_id)


_TOOL_PROGRAM = b"""
import json
import os
import sys

data = json.load(sys.stdin)
assert set(data) == {"args", "state", "metadata"}
send = os.fdopen(int(os.environ["LINNEX_CALL_FD"]), "w")
receive = os.fdopen(int(os.environ["LINNEX_REPLY_FD"]))
state = data["state"]
for name in ("state.set_nested", "state.get_nested"):
    kwargs = {"path": "session.value"}
    if name == "state.set_nested":
        kwargs["value"] = data["args"]["value"]
    print(json.dumps({"name": name, "kwargs": kwargs, "state": state}), file=send, flush=True)
    response = json.loads(receive.readline())
    assert response["status"] == "ok"
    state = response["state"]
message = {"result": response["result"], "state": state}
kwargs = {"slot_id": "conversation", "blocks": [{"type": "text", "block_id": "note", "markdown": response["result"]}]}
print(json.dumps({"name": "ui.render", "kwargs": kwargs, "state": state}), file=send, flush=True)
issued = json.loads(receive.readline())
assert issued["status"] == "ok"
message["effect_id"] = issued["result"]["effect_id"]
if data["args"].get("replace_effect"):
    message["platform_effects"] = [{"effect_id": "unissued"}]
print(json.dumps(message))
"""


async def test_kata_capabilities(
    sandbox_client: SandboxClient, system_user_id: str, unique_id: str
) -> None:
    files = read_project(_EXAMPLES / "programs" / "python")
    files["main.py"] = _TOOL_PROGRAM
    files["snapshot.txt"] = unique_id.encode()
    published = await sandbox_client.rebuild(project(files, system_user_id, unique_id))
    try:
        claims, ctx = signed_invocation(
            system_user_id, unique_id, ["state.set_nested", "state.get_nested", "ui.render"]
        )
        call = CodeExecutionRequest(
            program_id=published.program_id,
            context=ctx,
            args={"value": unique_id},
            timeout_seconds=120,
        )
        response = await sandbox_client.execute(call, timeout=125)
        assert isinstance(response.result, dict), response.error
        assert response.result["result"] == unique_id
        assert response.result["state"] == {"session": {"value": unique_id}}
        (issued,) = response.platform_effects
        assert issued.effect_id == response.result["effect_id"]
        assert (
            issued.origin.capability_name == "ui.render" and issued.origin.session_id == unique_id
        )
        invalid = call.model_copy(update={"args": {"value": unique_id, "replace_effect": True}})
        rejected = await sandbox_client.execute(invalid, timeout=125)
        assert rejected.status == "failed" and rejected.error is not None
        assert "untrusted platform effects" in rejected.error.message
        claims.allowed_capabilities = ["state.set_nested"]
        call.context.execution_token = issue_execution_token(claims)
        denied = await sandbox_client.execute(call, timeout=125)
        assert denied.error and "not allowed" in denied.error.message
    finally:
        await sandbox_client.drop(published.sandbox_guest_id)


@pytest.mark.usefixtures("sandbox_services")
async def test_kata_a2a(
    sandbox_client: SandboxClient, system_user_id: str, unique_id: str
) -> None:
    files = {
        "sandbox.toml": b'[invoke]\nkind="a2a"\nargv=["python3", "server.py"]\nlisten_port=8300\n',
        "snapshot.txt": unique_id.encode(),
        "server.py": b"""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer

class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        assert self.path == "/invoke"
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        print('{"name":"state.get_nested"}', flush=True)
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(body).encode())

HTTPServer(("127.0.0.1", int(os.environ["GUEST_LISTEN_PORT"])), Handler).serve_forever()
""",
    }
    data = project(files, system_user_id, unique_id)
    published = await sandbox_client.rebuild(data)
    try:
        _, ctx = signed_invocation(system_user_id, unique_id, ["http.get"])
        call = CodeExecutionRequest(
            program_id=published.program_id,
            context=ctx,
            args={"text": "Привет"},
            metadata={"id": unique_id},
            timeout_seconds=120,
        )
        result = await sandbox_client.execute(call, timeout=125)
        assert result.result == {"text": "Привет", "metadata": {"id": unique_id}}, result.error
    finally:
        await sandbox_client.drop(published.sandbox_guest_id)


async def test_python_project_sdk(
    sandbox_client: SandboxClient, system_user_id: str, unique_id: str, sandbox_services: dict[str, str]
) -> None:
    files = {
        "sandbox.toml": b'[invoke]\nkind="cli"\nargv=["python3","main.py"]\ninput="stdin_json"\noutput="json"',
        "main.py": b"""import json, os, sys
from linnex import capability
data = json.load(sys.stdin)
assert set(data) == {"args", "state", "metadata"}
response = capability("http.get", url=data["args"]["url"], timeout_seconds=15)
print(json.dumps({"status": response["status_code"], "label": os.environ["LABEL"]}))
""",
    }
    data = project(files, system_user_id, unique_id)
    published = await sandbox_client.rebuild(data)
    try:
        _, ctx = signed_invocation(system_user_id, unique_id, ["http.get"])
        url = sandbox_services["sandbox"] + "/sandbox/api/v1/capabilities/manifest"
        call = CodeExecutionRequest(
            program_id=published.program_id,
            context=ctx,
            args={"url": url},
            env={"LABEL": unique_id},
            timeout_seconds=120,
        )
        result = await sandbox_client.execute(call, timeout=125)
        assert result.result == {"label": unique_id, "status": 200}, result.error
    finally:
        await sandbox_client.drop(published.sandbox_guest_id)


@pytest.mark.usefixtures("sandbox_services")
async def test_concurrent_publish_uses_one_builder(
    sandbox_client: SandboxClient, system_user_id: str, unique_id: str
) -> None:
    files = {
        "sandbox.toml": b"""
[build]
steps = [["python3", "build.py"]]
outputs = ["artifact.json"]
[invoke]
kind = "cli"
argv = ["cat", "artifact.json"]
input = "stdin_json"
output = "json"
""",
        "build.py": b"""
import json
from pathlib import Path
boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
Path("artifact.json").write_text(json.dumps({"builder": boot}))
""",
        "snapshot.txt": unique_id.encode(),
    }
    data = project(files, system_user_id, unique_id)
    pubs = await asyncio.gather(*(sandbox_client.rebuild(data) for _ in range(3)))
    published = pubs[0]
    try:
        _, ctx = signed_invocation(system_user_id, unique_id, ["http.get"])
        assert all(item == published for item in pubs)
        call = CodeExecutionRequest(
            program_id=published.program_id, context=ctx, timeout_seconds=120
        )
        result = await sandbox_client.execute(call, timeout=125)
        assert isinstance(result.result, dict) and result.result["builder"], result.error
        assert published.image_digest
        replica = LocalReplica(require_active_company().company_id, published.image_digest)
        await asyncio.to_thread(replica.evict)
        restored = await sandbox_client.execute(call, timeout=125)
        assert restored.status == "completed" and restored.result == result.result, restored.error
        await asyncio.to_thread(replica.assert_installed)
        spans = await Span.list_by_flow_id_desc(unique_id, limit=30)
        activities = [s.attributes["sandbox.activity"] for s in spans if s.operation_name == "sandbox.compute"]
        assert activities.count("build") == 1
        assert activities.count("run") == 2
    finally:
        await sandbox_client.drop(published.sandbox_guest_id)


@pytest.mark.network
async def test_locked_wheel_in_clean_guests(sandbox_client: SandboxClient, system_user_id: str, unique_id: str):
    root = EXAMPLES_ROOT / "locked_python"
    files = {name: (root / name).read_bytes() for name in ("main.py", "sandbox.toml")}
    files["snapshot.txt"] = unique_id.encode()
    data = project(files, system_user_id, unique_id)
    published = await sandbox_client.rebuild(data)
    try:
        assert await sandbox_client.rebuild(data) == published
        boots: set[str] = set()
        for index in range(2):
            _, context = signed_invocation(system_user_id, unique_id, [])
            reply = await sandbox_client.execute(
                CodeExecutionRequest(
                    program_id=published.program_id, context=context,
                    args={"text": f"Real Guest {index}"}, timeout_seconds=120,
                ),
                timeout=125,
            )
            assert reply.status == "completed" and isinstance(reply.result, dict), reply.error
            assert reply.result["slug"] == f"real_guest_{index}"
            boot = reply.result["boot"]
            assert isinstance(boot, str) and boot and boot not in boots
            boots.add(boot)
    finally:
        await sandbox_client.drop(published.sandbox_guest_id)


@pytest.mark.usefixtures("wiki_service_http")
async def test_generic_linux_program_calls_signed_tool(
    sandbox_client: SandboxClient, system_user_id: str, unique_id: str, tmp_path: Path,
):
    root = EXAMPLES_ROOT / "native_cli"
    cpu = {"arm64": "aarch64", "amd64": "x86_64"}[generic_architecture()]
    binary = tmp_path / "report"
    compiler = await asyncio.create_subprocess_exec(
        "rustc", "--edition=2024", "--target", f"{cpu}-unknown-linux-musl",
        "-C", "linker=rust-lld", "-C", "opt-level=s", "-C", "strip=symbols",
        str(root / "main.rs"), "-o", str(binary), cwd="apps/sandbox",
    )
    assert await compiler.wait() == 0
    files = {"sandbox.toml": (root / "sandbox.toml").read_bytes(), "bin/report": binary.read_bytes()}
    published = await sandbox_client.rebuild(project(files, system_user_id, unique_id, "generic"))
    try:
        for grant in ("tools.wiki_parse_markdown", "tools.finish"):
            _, context = signed_invocation(system_user_id, unique_id, [grant], tool_call_id=unique_id)
            reply = await sandbox_client.execute(
                CodeExecutionRequest(program_id=published.program_id, context=context, timeout_seconds=120),
                timeout=125,
            )
            if grant == "tools.finish":
                assert reply.status == "failed" and reply.error and reply.error.stage == "security"
            else:
                assert reply.status == "completed" and isinstance(reply.result, dict), reply.error
                assert reply.result["status"] == "ok"
                assert reply.result["result"] == {"notice_count": 0, "notices": []}
    finally:
        await sandbox_client.drop(published.sandbox_guest_id)


@pytest.mark.network
@pytest.mark.usefixtures("wiki_service_http")
async def test_generic_lua_tool(sandbox_client: SandboxClient, system_user_id: str, unique_id: str):
    """Build a language outside the SDK list, with a native library and no external runtime."""
    files = example_lua_project()
    files["snapshot.txt"] = unique_id.encode()
    data = project(files, system_user_id, unique_id, "generic")
    published = await sandbox_client.rebuild(data)
    try:
        assert await sandbox_client.rebuild(data) == published
        for text, words in [("Lua", 1), ("Вызов из Lua", 3)]:
            _, context = signed_invocation(
                system_user_id, unique_id, ["tools.wiki_parse_markdown"], tool_call_id=unique_id,
            )
            reply = await sandbox_client.execute(
                CodeExecutionRequest(
                    program_id=published.program_id, context=context,
                    args={"text": text}, timeout_seconds=120,
                ),
                timeout=125,
            )
            assert reply.status == "completed", reply.error
            assert reply.result == {"text": f"Words: {words}, Wiki notices: 0"}
    finally:
        await sandbox_client.drop(published.sandbox_guest_id)


@pytest.mark.network
async def test_registry_artifacts_in_guest(sandbox_client: SandboxClient, system_user_id: str, unique_id: str):
    """Check the published bytes for registries outside the wheel, gem and Alpine examples."""
    manifest = b"""language = "python"
[invoke]
kind = "cli"
argv = ["python3", "verify.py"]
input = "stdin_json"
output = "json"
""" + Path("tests/sandbox/guest/registry.lock").read_bytes()
    for example in ("java_report", "dotnet_plural"):
        source = parse_sandbox_toml((EXAMPLES_ROOT / example / "sandbox.toml").read_bytes())
        for name, pin in source.build.dependencies.items():
            manifest += (
                f"\n[runtime.dependencies.{json.dumps(name)}]\n"
                f'url = {json.dumps(pin.url)}\nsha256 = "{pin.sha256}"\nsize = {pin.size}\n'
            ).encode()
    packages = parse_sandbox_toml(manifest).runtime.dependencies
    assert set(packages) == {"cargo", "github", "go", "gson.jar", "npm", "humanizer.nupkg"}
    files = {
        "sandbox.toml": manifest,
        "snapshot.txt": unique_id.encode(),
        "verify.py": b"""import hashlib
import json
import sys
from pathlib import Path

names = json.load(sys.stdin)["args"]["names"]
print(json.dumps({name: hashlib.sha256(Path(name).read_bytes()).hexdigest() for name in names}))
""",
    }
    published = await sandbox_client.rebuild(project(files, system_user_id, unique_id))
    try:
        _, context = signed_invocation(system_user_id, unique_id, [])
        reply = await sandbox_client.execute(
            CodeExecutionRequest(
                program_id=published.program_id, context=context,
                args={"names": list(packages)}, timeout_seconds=120,
            ),
            timeout=125,
        )
        assert reply.status == "completed", reply.error
        assert reply.result == {name: pkg.sha256 for name, pkg in packages.items()}
    finally:
        await sandbox_client.drop(published.sandbox_guest_id)


@pytest.mark.network
@pytest.mark.usefixtures("wiki_service_http")
@pytest.mark.parametrize(
    ("example", "grants", "cases"),
    [
        (
            "python_patch",
            [],
            [
                ({"patch": [{"op": "add", "path": "/key", "value": value}]}, {"python": "3.12.16", "key": value})
                for value in ("one", "two")
            ],
        ),
        (
            "node_links",
            ["tools.wiki_parse_markdown"],
            [
                ({"text": "См. https://example.org/docs"}, {"text": "Links: https://example.org/docs\nWiki notices: 0"}),
                ({"text": "Нет ссылок"}, {"text": "Links: \nWiki notices: 0"}),
            ],
        ),
        (
            "go_wrap",
            ["tools.wiki_parse_markdown"],
            [
                ({"text": "one two three"}, {"text": "one two\nthree\nWiki notices: 0"}),
                ({"text": "Go"}, {"text": "Go\nWiki notices: 0"}),
            ],
        ),
        (
            "java_report",
            ["tools.wiki_parse_markdown"],
            [
                ({"text": "Java VM"}, {"text": "Characters: 7\nWiki notices: 0"}),
                ({"text": "Код🚀"}, {"text": "Characters: 4\nWiki notices: 0"}),
            ],
        ),
        (
            "php_version",
            ["tools.wiki_parse_markdown"],
            [
                ({"text": "2.5.1"}, {"text": "accepted\nWiki notices: 0"}),
                ({"text": "3.0.0"}, {"text": "rejected\nWiki notices: 0"}),
            ],
        ),
        (
            "dotnet_plural",
            ["tools.wiki_parse_markdown"],
            [
                ({"text": "child"}, {"text": "children\nWiki notices: 0"}),
                ({"text": "book"}, {"text": "books\nWiki notices: 0"}),
            ],
        ),
        (
            "rust_unicode",
            [],
            [({"text": "Cafe\u0301"}, {"text": "Café"}), ({"text": "и\u0306"}, {"text": "й"})],
        ),
    ],
    ids=["uv", "npm", "go", "maven", "php", "nuget", "cargo"],
)
async def test_locked_project(
    sandbox_client: SandboxClient,
    system_user_id: str,
    unique_id: str,
    example: str,
    grants: list[str],
    cases: list[tuple[JsonObject, JsonObject]],
):
    """Publish a fresh snapshot and invoke the same ID with two different inputs."""
    files = read_project(EXAMPLES_ROOT / example)
    files["snapshot.txt"] = unique_id.encode()
    language = parse_sandbox_toml(files["sandbox.toml"]).language
    assert language
    data = project(files, system_user_id, unique_id, language)
    published = await sandbox_client.rebuild(data)
    try:
        assert await sandbox_client.rebuild(data) == published
        for args, expected in cases:
            _, context = signed_invocation(
                system_user_id, unique_id, grants, tool_call_id=unique_id if grants else None,
            )
            reply = await sandbox_client.execute(
                CodeExecutionRequest(program_id=published.program_id, context=context, args=args, timeout_seconds=120),
                timeout=125,
            )
            assert reply.status == "completed", reply.error
            assert reply.result == expected, reply.result
    finally:
        await sandbox_client.drop(published.sandbox_guest_id)
