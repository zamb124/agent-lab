"""Сборка и повторный запуск публикации на локальном узле Kata с KVM."""

from __future__ import annotations

import asyncio
import os
from collections.abc import Iterator
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from apps.sandbox.di import SandboxDi
from apps.sandbox.services.programs import ProgramInput, ProgramService
from core.capabilities import (
    CapabilityExecutionContext,
    CapabilityExecutionTokenClaims,
    execution_token_exp,
    issue_execution_token,
)
from core.context.context import require_active_company
from core.sandbox.build import BuildEnvironment
from core.sandbox.program import ProgramStore
from core.sandbox.registry import SandboxProgram
from scripts.testing.sandbox_kata import LimaWorker, prepare_project, read_project

_EXAMPLES = Path("docs/research/sandbox")
_PROJECTS = [
    *(path.parent for path in sorted((_EXAMPLES / "programs").glob("*/sandbox.toml"))),
    _EXAMPLES / "php-semver",
]


@pytest.fixture
def kata_kit() -> Path:
    location = os.environ.get("LINNEX_KATA_KIT")
    if not location:
        pytest.skip("Требуется локальный узел Kata и путь LINNEX_KATA_KIT")
    return Path(location) / "environments"


@pytest.fixture
def store(tmp_path: Path) -> Iterator[ProgramStore]:
    with TemporaryDirectory(dir=tmp_path) as directory:
        yield ProgramStore(Path(directory), company_id=require_active_company().company_id, max_bytes=1 << 30)


@pytest.mark.parametrize("project", _PROJECTS, ids=[p.name for p in _PROJECTS])
@pytest.mark.asyncio
@pytest.mark.timeout(240, func_only=True)
async def test_kata_publication(
    project: Path, kata_kit: Path, store: ProgramStore, unique_id: str, sandbox_di: SandboxDi
) -> None:
    kit = kata_kit / project.name
    env = BuildEnvironment.model_validate_json((kit / "environment.json").read_bytes())
    files = read_project(project)
    files["snapshot.txt"] = unique_id.encode()
    job = prepare_project(kit, env, store, files)
    files.clear()
    program = await job.publish(LimaWorker(store), timeout=90)
    try:
        repeated = await job.publish(LimaWorker(store), timeout=90)
        assert repeated.program_id == program.program_id
        assert repeated.manifest_digest == program.manifest_digest
        del job
        boots: set[str] = set()
        for version, expected in (("2.5.1", True), ("3.0.0", False)):
            service = ProgramService(LimaWorker(store), sandbox_di.capability_registry)
            result = await service.execute(
                program.program_id,
                ProgramInput(args={"version": version}, state={"n": 5}, metadata={}),
                timeout=60,
            )
            assert result["ok"] is expected
            assert result["state"] == {"n": 5}
            assert result["routes"] == 0
            assert result["source"] is result["writable"] is False
            boot = result["boot"]
            assert isinstance(boot, str) and boot and boot not in boots
            boots.add(boot)
    finally:
        _ = await SandboxProgram.delete_by_id(program.program_id)


_TOOL_PROGRAM = b"""
import json
import asyncio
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
print(json.dumps({"result": response["result"], "state": state}))
"""


@pytest.mark.asyncio
@pytest.mark.timeout(240, func_only=True)
async def test_kata_capabilities(
    kata_kit: Path, store: ProgramStore, unique_id: str, sandbox_di: SandboxDi, system_user_id: str
) -> None:
    kit = kata_kit / "python"
    env = BuildEnvironment.model_validate_json((kit / "environment.json").read_bytes())
    files = read_project(_EXAMPLES / "programs" / "python")
    files["main.py"] = _TOOL_PROGRAM
    files["snapshot.txt"] = unique_id.encode()
    worker = LimaWorker(store)
    service = ProgramService(worker, sandbox_di.capability_registry)
    job = prepare_project(kit, env, store, files)
    program = await job.publish(worker, timeout=90)
    try:
        claims = CapabilityExecutionTokenClaims(
            company_id=require_active_company().company_id, user_id=system_user_id,
            flow_id="kata", branch_id="main", session_id=unique_id, task_id=unique_id,
            context_id=unique_id, channel="a2a", exp=execution_token_exp(240),
            allowed_capabilities=["state.set_nested", "state.get_nested"],
        )
        context = CapabilityExecutionContext(
            execution_token=issue_execution_token(claims), company_id=claims.company_id, user_id=claims.user_id,
            flow_id=claims.flow_id, branch_id=claims.branch_id, session_id=claims.session_id, task_id=claims.task_id,
            context_id=claims.context_id, channel=claims.channel,
        )
        data = ProgramInput(args={"value": unique_id}, state={}, metadata={})
        result = await service.execute(program.program_id, data, timeout=60, context=context)
        assert result == {"result": unique_id, "state": {"session": {"value": unique_id}}}
        claims.max_calls = 1
        context.execution_token = issue_execution_token(claims)
        with pytest.raises(PermissionError, match="max_calls"):
            _ = await service.execute(program.program_id, data, timeout=60, context=context)
        claims.allowed_capabilities = ["state.set_nested"]
        claims.max_calls = 0
        context.execution_token = issue_execution_token(claims)
        with pytest.raises(ValueError, match="Capability not allowed by execution token: state.get_nested"):
            _ = await service.execute(program.program_id, data, timeout=60, context=context)
        with pytest.raises(PermissionError, match="signed invocation"):
            _ = await service.execute(program.program_id, data, timeout=60)
        await asyncio.to_thread(worker.check_idle)
    finally:
        _ = await SandboxProgram.delete_by_id(program.program_id)


@pytest.mark.asyncio
@pytest.mark.timeout(150, func_only=True)
async def test_kata_a2a(kata_kit: Path, store: ProgramStore, unique_id: str, sandbox_di: SandboxDi) -> None:
    kit = kata_kit / "python"
    env = BuildEnvironment.model_validate_json((kit / "environment.json").read_bytes())
    files = {
        "sandbox.toml": b'[invoke]\nkind="a2a"\nargv=["python3", "server.py"]\nlisten_port=8300\n',
        "snapshot.txt": unique_id.encode(),
        "server.py": b"""
import json
import asyncio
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
    worker = LimaWorker(store)
    service = ProgramService(worker, sandbox_di.capability_registry)
    program = await prepare_project(kit, env, store, files).publish(worker, timeout=90)
    try:
        data = ProgramInput(args={"text": "Привет"}, state={}, metadata={"id": unique_id})
        result = await service.execute(program.program_id, data, timeout=60)
        assert result == {"text": "Привет", "metadata": {"id": unique_id}}
    finally:
        _ = await SandboxProgram.delete_by_id(program.program_id)


@pytest.mark.asyncio
@pytest.mark.timeout(150, func_only=True)
async def test_kata_cancel_running_program(kata_kit: Path, store: ProgramStore) -> None:
    kit = kata_kit / "python"
    env = BuildEnvironment.model_validate_json((kit / "environment.json").read_bytes())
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
    worker = LimaWorker(store)
    digest = await prepare_project(kit, env, store, files).deploy(worker, timeout=90)
    started = asyncio.Event()

    async def on_started(body: bytes) -> bytes:
        assert body == b'{"name":"state.get_nested"}'
        started.set()
        return b"{}"

    async with asyncio.TaskGroup() as executions:
        execution = executions.create_task(worker.invoke(
            digest, build=False, payload=b'{"args":{},"state":{},"metadata":{}}', timeout=90, call=on_started
        ))
        _ = await started.wait()
        await asyncio.sleep(0.2)
        async with asyncio.timeout(25):
            _ = execution.cancel()
            with pytest.raises(asyncio.CancelledError):
                _ = await execution
    await asyncio.to_thread(worker.check_idle)
