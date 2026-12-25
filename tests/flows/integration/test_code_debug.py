"""Сеанс исполнения удерживает одну VM от первой строки до результата."""

import asyncio
from contextlib import asynccontextmanager
from uuid import uuid4

import pytest

from core.capabilities import CAPABILITY_LANGUAGES, CapabilityManifest, CodeValidationRequest
from core.capabilities.debug import DebugChannel, DebugCommand, DebugSession
from core.capabilities.models import function_sandbox_policy
from tests.sandbox.publication import SandboxActor, publish_function

_SOURCES = {
    "python": (
        "async def run(args, state):\n    total = 20\n    total += 1\n"
        "    for index in range(300):\n        total += 0\n    return total * 2"
    ),
    "javascript": "async function run(args,state){\nlet total=20;\ntotal++;\nreturn total * 2;\n}",
    "typescript": "async function run(args:any,state:any){\nlet total:number=20;\ntotal++;\nreturn total * 2;\n}",
    "go": "func run(args, state map[string]any) (any,error) {\ntotal:=20\ntotal++\nreturn total * 2,nil\n}",
    "csharp": (
        "using System.Collections.Generic;\nusing System.Threading.Tasks;\n"
        "Task<object?> run(Dictionary<string,object?> args, Dictionary<string,object?> state){\n"
        "var total=20;\ntotal++;\nreturn Task.FromResult<object?>(total * 2);\n}"
    ),
}


@asynccontextmanager
async def debug_session(flows_client, auth_headers_system, payload):
    url = "/flows/api/v1/code/"
    session = {"session_id": str(uuid4())}
    payload["debug"].update(session)
    run = asyncio.create_task(flows_client.post(url + "execute", headers=auth_headers_system, timeout=190, json=payload))

    async def get_pause():
        while True:
            status = await flows_client.post(url + "debug", headers=auth_headers_system, json=session)
            assert status.status_code == 200, status.text
            pause = status.json()["pause"]
            if pause:
                return pause
            assert not run.done(), run.result().text
            await asyncio.sleep(0.12)

    async def resume(pause, action):
        command = {**session, "action": action, "pause_id": pause["pause_id"]}
        resumed = await flows_client.post(url + "debug", headers=auth_headers_system, json=command)
        assert resumed.status_code == 200, resumed.text

    try:
        yield run, get_pause, resume
    finally:
        if not run.done():
            await flows_client.post(url + "debug", headers=auth_headers_system, json={**session, "action": "stop"})
            _ = await run


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.timeout(240)
async def test_debug_function(language: str, flows_client, auth_headers_system, flows_service, sandbox_services) -> None:
    source = _SOURCES[language]
    start = next(i for i, line in enumerate(source.splitlines(), 1) if "20" in line)
    last = next(i for i, line in enumerate(source.splitlines(), 1) if "return" in line)
    payload = {
        "node_type": "code", "node_config": {"language": language, "code": source},
        "state": {}, "debug": {"breakpoints": [last]},
    }
    async with debug_session(flows_client, auth_headers_system, payload) as (run, get_pause, resume):
        async with asyncio.timeout(160):
            for index, action in enumerate(("over", "continue", "continue")):
                pause = await get_pause()
                assert pause["line"] == (start, start + 1, last)[index], pause
                if index:
                    assert pause["variables"]["total"] == 19 + index
                await resume(pause, action)
            result = await run
            assert result.json()["success"], result.text
            assert result.json()["output_state"]["result"] == 42


@pytest.mark.asyncio
@pytest.mark.timeout(360)
async def test_step_ownership_and_replay(di, unique_id: str, system_user_id, sandbox_client) -> None:
    session = DebugSession(session_id=uuid4())
    redis = di.node_constructor.redis_client
    context = SandboxActor(system_user_id, unique_id).context()
    owner = DebugChannel(redis, context.company_id, system_user_id, session.session_id)
    source = CodeValidationRequest(
        kind="node", language="python", context=context, debug=True, entrypoint=None,
        code='def run(args, state):\n    api_key = "hidden"\n    return 42\n',
        sandbox=function_sandbox_policy(90), wall_time_limit_seconds=90,
        capability_manifest=CapabilityManifest(version="capabilities.v1", capabilities=[]),
    )
    request = await publish_function(source, args={}, state={"preserved": True})
    request.debug = session
    status = DebugCommand(session_id=session.session_id)
    await owner.start()
    run = asyncio.create_task(sandbox_client.execute(request, timeout=100))
    try:
        async with asyncio.timeout(100):
            for line in (2, 3):
                while not (pause := (await owner.control(status)).pause):
                    assert not run.done(), run.result()
                    await asyncio.sleep(0.025)
                assert pause.line == line
                if line == 3:
                    assert pause.variables["api_key"] == "•••"
                resume = DebugCommand(session_id=session.session_id, action="over", pause_id=pause.pause_id)
                for company, user in [("other", system_user_id), (context.company_id, "other")]:
                    other = DebugChannel(redis, company, user, session.session_id)
                    assert (await other.control(status)).pause is None
                    with pytest.raises(ValueError, match="Stale"):
                        await other.control(resume)
                await owner.control(resume)
                with pytest.raises(ValueError, match="Stale"):
                    await owner.control(resume)
            reply = await run
            assert reply.status == "completed" and reply.result == 42, reply
            assert reply.state == {"preserved": True}
    finally:
        if not run.done():
            await owner.control(DebugCommand(session_id=session.session_id, action="stop"))
            run.cancel()
            await asyncio.gather(run, return_exceptions=True)
        await owner.close()


@pytest.mark.timeout(180)
async def test_map_step_into_out_and_stop(flows_client, auth_headers_system, flows_service, sandbox_services) -> None:
    source = (
        "async def run(args, state):\n"
        "    result = double(args['item'])\n"
        "    return result\n"
        "def double(value):\n"
        "    doubled = value * 2\n"
        "    return doubled\n"
    )
    payload = {
        "node_type": "map", "state": {"items": [7, 8]}, "debug": {},
        "node_config": {
            "language": "python", "code": source, "entrypoint": "run", "input_mapping": {"items": "@state:items"},
        },
    }
    async with debug_session(flows_client, auth_headers_system, payload) as (run, get_pause, resume):
        async with asyncio.timeout(150):
            for line, action in [(2, "into"), (5, "out"), (3, "continue"), (2, "stop")]:
                pause = await get_pause()
                assert pause["line"] == line
                if line == 5:
                    assert pause["stack"] == ["double", "run"]
                    assert pause["variables"]["value"] == 7
                if line == 3:
                    assert pause["variables"]["result"] == 14
                if action == "stop":
                    assert pause["variables"]["args"]["item"] == 8
                await resume(pause, action)
            result = await run
            assert not result.json()["success"], result.text
            assert "stopped" in result.text
