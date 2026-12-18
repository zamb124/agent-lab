"""Сборка и повторный запуск публикации на локальном узле Kata с KVM."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.code_templates import starter_template_code
from apps.flows.src.state.cancellation import CancellationToken
from apps.sandbox.capability.services.execution_budget import ExecutionBudget
from apps.sandbox.di import SandboxDi
from apps.sandbox.services.pool import ProgramPool
from apps.sandbox.services.programs import ProgramInput, ProgramService
from apps.sandbox.services.sdk import function_project
from core.capabilities import (
    CapabilityCallRequest,
    CapabilityExecutionContext,
    CapabilityExecutionTokenClaims,
    CapabilityLanguage,
    CapabilityManifest,
    CodeExecutionResponse,
    execution_token_exp,
    issue_execution_token,
)
from core.capabilities.cancellation import ExecutionCancelled
from core.capabilities.models import PlatformEffectEnvelope
from core.config import get_settings
from core.context.context import require_active_company, require_context, reset_context, set_context
from core.db.advisory_lock import session_advisory_lock
from core.models.identity_models import User
from core.sandbox.build import ProgramBuild
from core.sandbox.guest.providers.toml import parse_sandbox_toml
from core.sandbox.program import ProgramStore
from core.sandbox.registry import SandboxProgram
from scripts.testing.sandbox_kata import check_idle, evict, local_kit, local_worker, read_project
from tests.capabilities.capability_language_helpers import interrupt_capability_code
from tests.fixtures.ai_provider_defaults import make_test_company
from tests.sandbox.guest.http_helpers import (
    code_agent_headers,
    create_code_agent_flow,
    ensure_code_agent_catalog,
    upload_code_agent_file,
)

_EXAMPLES = Path("docs/research/sandbox")
_PROJECTS = [
    *(path.parent for path in sorted((_EXAMPLES / "programs").glob("*/sandbox.toml"))),
    _EXAMPLES / "php-semver",
]


@pytest.fixture
async def service() -> AsyncIterator[ProgramService]:
    settings = get_settings()
    async with ProgramPool.open(settings.sandbox_exec) as pool:
        yield ProgramService(settings.database, pool)


@pytest.fixture
def kata_kit() -> Path:
    return local_kit() / "environments"


@pytest.fixture
def store(tmp_path: Path) -> Iterator[ProgramStore]:
    with TemporaryDirectory(dir=tmp_path) as directory:
        yield ProgramStore(Path(directory), company_id=require_active_company().company_id, max_bytes=1 << 30)


@pytest.mark.parametrize("project", _PROJECTS, ids=[p.name for p in _PROJECTS])
@pytest.mark.asyncio
@pytest.mark.timeout(240, func_only=True)
async def test_kata_publication(
    project: Path, kata_kit: Path, store: ProgramStore, unique_id: str, service: ProgramService
) -> None:
    kit = kata_kit / project.name
    files = read_project(project)
    files["snapshot.txt"] = unique_id.encode()
    job = ProgramBuild.from_directory(kit, store, files)
    files.clear()
    worker = local_worker(store)
    program = await service.publish(job, worker=worker, timeout=90)
    try:
        repeated = await service.publish(job, worker=worker, timeout=90)
        assert repeated.program_id == program.program_id
        assert repeated.manifest_digest == program.manifest_digest
        del job
        await asyncio.to_thread(evict, worker, program.manifest_digest)
        assert not await worker.installed(program.manifest_digest)
        boots: set[str] = set()
        for version, expected, hot in (("2.5.1", True, False), ("3.0.0", False, False), ("2.5.1", True, True)):
            if hot:
                async with asyncio.timeout(45):
                    await service.pool.wait_ready(program.program_id)
            async with service.reserve(program.program_id, store=store, worker=worker, timeout=60) as ready:
                assert ready.hot is hot
                data = ProgramInput(args={"version": version}, state={"n": 5}, metadata={})
                result = await ready.execute(data)
                with pytest.raises(RuntimeError, match="already assigned"):
                    _ = await ready.execute(data)
            assert result["ok"] is expected
            assert result["state"] == {"n": 5}
            assert result["routes"] == 0
            assert result["source"] is result["writable"] is False
            boot = result["boot"]
            assert isinstance(boot, str) and boot and boot not in boots
            boots.add(boot)
    finally:
        _ = await SandboxProgram.delete_by_id(program.program_id)


@pytest.mark.asyncio
@pytest.mark.timeout(120, func_only=True)
async def test_pool_ownership_eviction_and_expiry(
    kata_kit: Path, store: ProgramStore, unique_id: str, service: ProgramService, tmp_path: Path,
) -> None:
    worker = local_worker(store)
    foreign = ProgramStore(tmp_path / "foreign", company_id=f"other_{unique_id}", max_bytes=1 << 30)
    files = read_project(_EXAMPLES / "programs" / "python")
    programs: list[SandboxProgram] = []
    try:
        for suffix in ("first", "second"):
            files["snapshot.txt"] = f"{unique_id}-{suffix}".encode()
            job = ProgramBuild.from_directory(kata_kit / "python", store, files)
            programs.append(await service.publish(job, worker=worker, timeout=45))
        first, second = programs
        config = get_settings().sandbox_exec.model_copy(update={"warm_capacity": 1, "warm_idle_seconds": 1})
        async with ProgramPool.open(config) as pool:
            pool.warm(first, store, worker)
            pool.warm(first, store, worker)
            await pool.wait_ready(first.program_id)
            with pytest.raises(ValueError, match="another company"):
                async with pool.reserve(first, foreign, local_worker(foreign)):
                    pytest.fail("foreign reservation")
            await pool.wait_ready(first.program_id)
            pool.warm(second, store, worker)
            with pytest.raises(KeyError):
                await pool.wait_ready(first.program_id)
            await pool.wait_ready(second.program_id)
            await asyncio.sleep(1.1)
            with pytest.raises(KeyError):
                await pool.wait_ready(second.program_id)
            pool.warm(first, store, worker)
            await pool.drain()
            with pytest.raises(KeyError):
                await pool.wait_ready(first.program_id)
        await asyncio.to_thread(check_idle, worker)
    finally:
        for program in programs:
            _ = await SandboxProgram.delete_by_id(program.program_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["python", "javascript", "typescript", "csharp"])
@pytest.mark.timeout(240, func_only=True)
async def test_sdk_module_initializes_after_assignment(
    language: CapabilityLanguage, store: ProgramStore, unique_id: str, service: ProgramService,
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
    manifest = CapabilityManifest(version="module", capabilities=[])
    files = function_project(language, code, "Run" if language == "csharp" else None, manifest)
    worker = local_worker(store)
    job = ProgramBuild.from_directory(local_kit() / "sdk" / language, store, files, is_function=True)
    program = await service.publish(job, worker=worker, timeout=180)
    try:
        service.pool.warm(program, store, worker)
        for request in (unique_id, f"{unique_id}-repeat"):
            async with asyncio.timeout(45):
                await service.pool.wait_ready(program.program_id)
            async with service.reserve(program.program_id, store=store, worker=worker, timeout=30) as ready:
                assert ready.hot
                data = ProgramInput(args={}, state={"variables": {"request": request}}, metadata={})
                result = CodeExecutionResponse.model_validate(await ready.execute(data))
                assert result.status == "completed"
                assert result.result == request
        await service.pool.drain()
        await asyncio.to_thread(check_idle, worker)
    finally:
        _ = await SandboxProgram.delete_by_id(program.program_id)


def _invocation(
    system_user_id: str, unique_id: str, allowed: list[str],
) -> tuple[CapabilityExecutionTokenClaims, CapabilityExecutionContext]:
    claims = CapabilityExecutionTokenClaims(
        company_id=require_active_company().company_id, user_id=system_user_id,
        flow_id="kata", branch_id="main", session_id=unique_id, task_id=unique_id,
        context_id=unique_id, channel="a2a", exp=execution_token_exp(240),
        allowed_capabilities=allowed,
    )
    context = CapabilityExecutionContext(
        execution_token=issue_execution_token(claims), company_id=claims.company_id, user_id=claims.user_id,
        flow_id=claims.flow_id, branch_id=claims.branch_id, session_id=claims.session_id, task_id=claims.task_id,
        context_id=claims.context_id, channel=claims.channel,
    )
    return claims, context


@pytest.mark.asyncio
@pytest.mark.parametrize("language", ["csharp", "go", "python", "javascript", "typescript"])
@pytest.mark.parametrize("operation", ["http.get", "flow.ask_user"])
@pytest.mark.timeout(240, func_only=True)
async def test_sdk_program(
    operation: str,
    language: CapabilityLanguage, kata_kit: Path, store: ProgramStore, unique_id: str,
    service: ProgramService, sandbox_di: SandboxDi, system_user_id: str, sandbox_services: dict[str, str],
) -> None:
    kit = kata_kit / language
    manifest = await sandbox_di.capability_registry.manifest()
    if operation == "flow.ask_user":
        code = interrupt_capability_code(language)
    else:
        code = starter_template_code(language)
    files = function_project(language, code, None, manifest)
    worker = local_worker(store)
    job = ProgramBuild.from_directory(kit, store, files, is_function=True)
    program = await service.publish(job, worker=worker, timeout=120)
    try:
        del job, files
        _, context = _invocation(system_user_id, unique_id, [operation])
        url = sandbox_services["sandbox"] + "/sandbox/api/v1/capabilities/manifest"
        data = ProgramInput(args={"url": url}, state={"request": unique_id}, metadata={})
        async with service.reserve(program.program_id, store=store, worker=worker, timeout=60, gateway=sandbox_di.capability_registry.call) as ready:
            reply = CodeExecutionResponse.model_validate(await ready.execute(data, context=context))
        if operation == "flow.ask_user":
            assert reply.status == "interrupted"
            assert reply.state == data.state
            assert reply.result is None
            assert reply.interrupt is not None
            assert reply.interrupt.kind == "user_message"
            assert reply.interrupt.body["question"] == "Need input"
        else:
            assert reply.status == "completed"
            assert reply.state == {"request": unique_id, "last_url": url}
            assert isinstance(reply.result, dict)
            assert reply.result["capabilities"]
        await service.pool.drain()
        await asyncio.to_thread(check_idle, worker)
    finally:
        _ = await SandboxProgram.delete_by_id(program.program_id)


@pytest.mark.parametrize("example", ["interrupt_cli", "a2a_python"])
@pytest.mark.asyncio
@pytest.mark.timeout(180, func_only=True)
async def test_code_agent_catalog(
    sandbox_di: SandboxDi,
    example: str, kata_kit: Path, store: ProgramStore, unique_id: str, service: ProgramService,
    system_user_id: str, flows_client_http: AsyncClient, auth_headers_system: dict[str, str], di: FlowsDi, office_service: object,
) -> None:
    _ = office_service
    headers = code_agent_headers(auth_headers_system)
    flow_id = f"ca_program_{unique_id}"
    node_id = "agent"
    source = Path("apps/sandbox/guest/examples") / example
    manifest = (source / "sandbox.toml").read_bytes()
    invoke = parse_sandbox_toml(manifest).invoke
    assert invoke.kind is not None and invoke.argv is not None
    await create_code_agent_flow(
        flows_client_http, headers, flow_id=flow_id, node_id=node_id,
        invoke_kind=invoke.kind, invoke_argv=invoke.argv, invoke_listen_port=invoke.listen_port,
    )
    catalog_id = await ensure_code_agent_catalog(flows_client_http, headers, flow_id=flow_id, node_id=node_id)
    for name in ("sandbox.toml", invoke.argv[1]):
        _ = await upload_code_agent_file(
            flows_client_http, headers, flow_id=flow_id, node_id=node_id,
            original_name=name, content=(source / name).read_bytes(),
        )
    owner = User(user_id=system_user_id, name="System Test User")
    token = set_context(require_context().model_copy(update={"user": owner}))
    try:
        files = await di.code_agent_source_service.snapshot(catalog_id=catalog_id)
    finally:
        reset_context(token)
    assert files["sandbox.toml"] == manifest
    kit = kata_kit / "python"
    job = ProgramBuild.from_directory(kit, store, files)
    worker = local_worker(store)
    program = await service.publish(job, worker=worker, timeout=90)
    try:
        del job, files
        text = f"Привет, {unique_id}"
        async with service.reserve(program.program_id, store=store, worker=worker, timeout=60, gateway=sandbox_di.capability_registry.call) as ready:
            result = await ready.execute(ProgramInput(args={"text": text}, state={}, metadata={}))
        assert result["text"] == text
        if example == "interrupt_cli":
            assert result["interrupt"] == {"kind": "user_message", "question": text}
        await service.pool.drain()
        await asyncio.to_thread(check_idle, worker)
    finally:
        _ = await SandboxProgram.delete_by_id(program.program_id)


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


@pytest.mark.asyncio
@pytest.mark.timeout(240, func_only=True)
async def test_kata_capabilities(
    sandbox_di: SandboxDi,
    kata_kit: Path, store: ProgramStore, unique_id: str, service: ProgramService, system_user_id: str
) -> None:
    kit = kata_kit / "python"
    files = read_project(_EXAMPLES / "programs" / "python")
    files["main.py"] = _TOOL_PROGRAM
    files["snapshot.txt"] = unique_id.encode()
    worker = local_worker(store)
    job = ProgramBuild.from_directory(kit, store, files)
    program = await service.publish(job, worker=worker, timeout=90)
    try:
        claims, context = _invocation(system_user_id, unique_id, ["state.set_nested", "state.get_nested", "ui.render"])
        data = ProgramInput(args={"value": unique_id}, state={}, metadata={})
        async with service.reserve(program.program_id, store=store, worker=worker, timeout=60, gateway=sandbox_di.capability_registry.call) as ready:
            result = await ready.execute(data, context=context)
        assert result["result"] == unique_id
        assert result["state"] == {"session": {"value": unique_id}}
        effects = result["platform_effects"]
        assert isinstance(effects, list) and len(effects) == 1
        issued = PlatformEffectEnvelope.model_validate(effects[0])
        assert issued.effect_id == result["effect_id"]
        assert issued.origin.capability_name == "ui.render"
        assert issued.origin.session_id == unique_id
        invalid = ProgramInput(args={"value": unique_id, "replace_effect": True}, state={}, metadata={})
        with pytest.raises(ValueError, match="effects do not match"):
            async with service.reserve(program.program_id, store=store, worker=worker, timeout=60, gateway=sandbox_di.capability_registry.call) as ready:
                _ = await ready.execute(invalid, context=context)
        claims.max_calls = 1
        context.execution_token = issue_execution_token(claims)
        with pytest.raises(PermissionError, match="max_calls"):
            async with service.reserve(program.program_id, store=store, worker=worker, timeout=60, gateway=sandbox_di.capability_registry.call) as ready:
                _ = await ready.execute(data, context=context)
        # A refreshed signature for the previous invocation retains its exhausted allowance.
        _, context = _invocation(system_user_id, f"{unique_id}-restricted", ["state.set_nested"])
        with pytest.raises(ValueError, match="Capability not allowed by execution token: state.get_nested"):
            async with service.reserve(program.program_id, store=store, worker=worker, timeout=60, gateway=sandbox_di.capability_registry.call) as ready:
                _ = await ready.execute(data, context=context)
        with pytest.raises(PermissionError, match="signed invocation"):
            async with service.reserve(program.program_id, store=store, worker=worker, timeout=60, gateway=sandbox_di.capability_registry.call) as ready:
                _ = await ready.execute(data)
        await service.pool.drain()
        await asyncio.to_thread(check_idle, worker)
    finally:
        _ = await SandboxProgram.delete_by_id(program.program_id)


@pytest.mark.asyncio
@pytest.mark.timeout(150, func_only=True)
async def test_kata_a2a(kata_kit: Path, store: ProgramStore, unique_id: str, service: ProgramService) -> None:
    kit = kata_kit / "python"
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
    worker = local_worker(store)
    job = ProgramBuild.from_directory(kit, store, files)
    program = await service.publish(job, worker=worker, timeout=90)
    try:
        data = ProgramInput(args={"text": "Привет"}, state={}, metadata={"id": unique_id})
        async with service.reserve(program.program_id, store=store, worker=worker, timeout=60) as unused:
            other = make_test_company(company_id=f"other_{unique_id}", name="Other")
            token = set_context(require_context().model_copy(update={"active_company": other}))
            try:
                with pytest.raises(ValueError, match="another company"):
                    _ = await unused.execute(data)
            finally:
                reset_context(token)
        with pytest.raises(RuntimeError, match="attempt closed"):
            _ = await unused.execute(data)
        await asyncio.to_thread(check_idle, worker)
        async with service.reserve(program.program_id, store=store, worker=worker, timeout=60) as ready:
            result = await ready.execute(data)
        assert result == {"text": "Привет", "metadata": {"id": unique_id}}
    finally:
        _ = await SandboxProgram.delete_by_id(program.program_id)


@pytest.mark.asyncio
@pytest.mark.timeout(150, func_only=True)
@pytest.mark.parametrize("source", ["asyncio", "flows"])
async def test_kata_cancel_running_program(
    kata_kit: Path, store: ProgramStore, di: FlowsDi, sandbox_di: SandboxDi, unique_id: str, system_user_id: str, source: str,
) -> None:
    kit = kata_kit / "python"
    files = {
        "sandbox.toml": b'[invoke]\nkind="cli"\nargv=["python3", "wait.py"]\ninput="stdin_json"\n',
        "wait.py": b"""
import os
import time

os.write(int(os.environ["LINNEX_CALL_FD"]), b'{"name":"state.get_nested"}\\n')
os.read(int(os.environ["LINNEX_REPLY_FD"]), 4096)
time.sleep(45)
print("{}")
""",
    }
    worker = local_worker(store)
    digest = await ProgramBuild.from_directory(kit, store, files).deploy(worker, timeout=90)
    started = asyncio.Event()

    async def on_started(body: bytes) -> bytes:
        assert body == b'{"name":"state.get_nested"}'
        started.set()
        return b"{}"

    async def run() -> None:
        async with worker.reserve(digest, build=False, timeout=90) as attempt:
            _ = await attempt.assign(b'{"args":{},"state":{},"metadata":{}}', call=on_started)

    if source == "flows":
        claims, context = _invocation(system_user_id, unique_id, ["sandbox.codegen"])
        request = CapabilityCallRequest(context=context, name="sandbox.codegen")
        budget = await ExecutionBudget.admit(sandbox_di.redis_client, request, claims)
        token = CancellationToken(context.task_id, di.redis_client)

        async def cancel_after_start() -> None:
            _ = await started.wait()
            await token.cancel()

        try:
            async with asyncio.TaskGroup() as executions:
                _ = executions.create_task(cancel_after_start())
                with pytest.raises(ExecutionCancelled):
                    await budget.run(run)
        finally:
            await token.cleanup()
    else:
        async with asyncio.TaskGroup() as executions:
            execution = executions.create_task(run())
            _ = await started.wait()
            await asyncio.sleep(0.2)
            async with asyncio.timeout(25):
                _ = execution.cancel()
                with pytest.raises(asyncio.CancelledError):
                    _ = await execution
    await asyncio.to_thread(check_idle, worker)


@pytest.mark.asyncio
@pytest.mark.timeout(240, func_only=True)
async def test_concurrent_publish_uses_one_builder(
    kata_kit: Path, store: ProgramStore, unique_id: str, service: ProgramService
) -> None:
    kit = kata_kit / "python"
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
    jobs = [ProgramBuild.from_directory(kit, store, files) for _ in range(3)]
    program_id = SandboxProgram.identity(jobs[0].build_key)
    try:
        async with asyncio.TaskGroup() as group:
            calls = [group.create_task(service.publish(job, worker=local_worker(store), timeout=150)) for job in jobs]
        publication = await SandboxProgram.require_published(program_id)
        assert all(task.result().manifest_digest == publication.manifest_digest for task in calls)
        worker = local_worker(store)
        async with service.reserve(program_id, store=store, worker=worker, timeout=60) as ready:
            answer = await ready.execute(ProgramInput(args={}, state={}, metadata={}))
        assert isinstance(answer["builder"], str) and answer["builder"]
        await service.pool.drain()
        await asyncio.to_thread(check_idle, worker)
    finally:
        _ = await SandboxProgram.delete_by_id(program_id)


@pytest.mark.asyncio
async def test_publication_wait_is_bounded_and_company_scoped(
    kata_kit: Path, store: ProgramStore, unique_id: str, service: ProgramService,
) -> None:
    kit = kata_kit / "python"
    files = read_project(_EXAMPLES / "programs" / "python")
    files["snapshot.txt"] = unique_id.encode()
    job = ProgramBuild.from_directory(kit, store, files)
    program_id = SandboxProgram.identity(job.build_key)
    worker = local_worker(store)
    other = make_test_company(company_id=f"other_{unique_id}", name="Other")
    token = set_context(require_context().model_copy(update={"active_company": other}))
    try:
        with pytest.raises(ValueError, match="worker belongs to another company"):
            _ = await service.publish(job, worker=worker, timeout=10)
        with pytest.raises(ValueError, match="worker belongs to another company"):
            async with service.reserve(program_id, store=store, worker=worker, timeout=10):
                pytest.fail("unexpected assignment")
    finally:
        reset_context(token)
    async with session_advisory_lock(
        get_settings().database.shared_url, "sandbox.program", program_id, wait_timeout=5,
    ):
        with pytest.raises(TimeoutError):
            _ = await service.publish(job, worker=worker, timeout=1)
    assert await SandboxProgram.get(program_id) is None
    async with session_advisory_lock(
        get_settings().database.shared_url, "sandbox.program", program_id, wait_timeout=5,
    ):
        assert await SandboxProgram.get(program_id) is None


@pytest.mark.asyncio
async def test_reservation_requires_company_store_and_bounded_deadline(
    service: ProgramService, store: ProgramStore, tmp_path: Path, unique_id: str,
) -> None:
    worker = local_worker(store)
    foreign = ProgramStore(tmp_path, company_id=f"other_{unique_id}", max_bytes=1 << 20)
    program_id = "a" * 64
    with pytest.raises(ValueError, match="program store belongs to another company"):
        async with service.reserve(program_id, store=foreign, worker=worker, timeout=10):
            pytest.fail("unexpected assignment")
    for timeout in (0, 601):
        with pytest.raises(ValueError, match="invalid reservation timeout"):
            async with service.reserve(program_id, store=store, worker=worker, timeout=timeout):
                pytest.fail("unexpected assignment")


@pytest.mark.asyncio
@pytest.mark.timeout(120, func_only=True)
async def test_python_project_sdk(
    sandbox_di: SandboxDi, store: ProgramStore, unique_id: str,
    service: ProgramService, system_user_id: str, sandbox_services: dict[str, str],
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
    worker = local_worker(store)
    job = ProgramBuild.from_directory(local_kit() / "sdk" / "python", store, files)
    program = await service.publish(job, worker=worker, timeout=90)
    try:
        _, context = _invocation(system_user_id, unique_id, ["http.get"])
        url = sandbox_services["sandbox"] + "/sandbox/api/v1/capabilities/manifest"
        data = ProgramInput(args={"url": url}, state={}, metadata={}, env={"LABEL": unique_id})
        async with service.reserve(
            program.program_id, store=store, worker=worker, timeout=60, gateway=sandbox_di.capability_registry.call,
        ) as ready:
            assert await ready.execute(data, context=context) == {"status": 200, "label": unique_id}
    finally:
        _ = await SandboxProgram.delete_by_id(program.program_id)
