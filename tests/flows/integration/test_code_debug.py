"""Сеанс исполнения удерживает одну VM от первой строки до результата."""

import asyncio
import hashlib
from contextlib import asynccontextmanager
from decimal import Decimal
from time import perf_counter
from uuid import UUID, uuid4

import pytest
from httpx2 import AsyncClient

from apps.flows.di import FlowsDi
from apps.flows.src.models.code_api import ExecuteResponse, ValidateResponse
from apps.flows.src.runners.remote import active_debug
from apps.flows.src.tools.code_tool import CodeTool
from apps.flows.src.tools.programs import snapshot_tool, tool_source
from apps.frontend.di import FrontendDi
from core.capabilities import CAPABILITY_LANGUAGES, CapabilityManifest, CodeValidationRequest
from core.capabilities.debug import (
    DebugAction,
    DebugChannel,
    DebugCommand,
    DebugException,
    DebugPage,
    DebugPageEntry,
    DebugPause,
    DebugSession,
    DebugStatus,
    StaleDebugCommand,
)
from core.capabilities.models import function_sandbox_policy
from core.clients.sandbox_client import SandboxClient
from core.context import require_active_company
from core.models.identity_models import Company
from core.models.sandbox_month import SandboxMonth
from core.types import JsonObject, require_json_array, require_json_object
from scripts.testing.sandbox_kata import warm_guest
from tests.fixtures.auth import set_test_company_member_roles
from tests.flows.fixtures.state import workflow_state
from tests.sandbox.debug_samples import (
    DEBUG_SOURCES,
    EXCEPTION_SOURCES,
    FIRST_START_SECONDS,
    PAGED_SOURCE,
    REPEAT_START_SECONDS,
    fresh_source,
    record_latency,
)
from tests.sandbox.publication import SandboxActor, publish_function


@asynccontextmanager
async def debug_session(flows_client: AsyncClient, auth_headers_system: dict[str, str], payload: JsonObject):
    url = "/flows/api/v1/code/"
    session = {"session_id": str(uuid4())}
    debug = require_json_object(payload["debug"])
    payload["debug"] = {**debug, **session}
    run = asyncio.create_task(flows_client.post(url + "execute", headers=auth_headers_system, timeout=190, json=payload))

    async def get_pause() -> DebugPause:
        while True:
            status = await flows_client.post(url + "debug", headers=auth_headers_system, json=session)
            assert status.status_code == 200, status.text
            pause = DebugStatus.model_validate_json(status.content).pause
            if pause:
                return pause
            assert not run.done(), run.result().text
            await asyncio.sleep(0.055)

    async def resume(pause: DebugPause | DebugException, action: DebugAction) -> None:
        command = {**session, "action": action, "pause_id": str(pause.pause_id)}
        resumed = await flows_client.post(url + "debug", headers=auth_headers_system, json=command)
        assert resumed.status_code == 200, resumed.text
        assert not DebugStatus.model_validate_json(resumed.content).stale
        if action in ("over", "finish"):
            repeated = await flows_client.post(url + "debug", headers=auth_headers_system, json=command)
            assert repeated.status_code == 200, repeated.text
            assert DebugStatus.model_validate_json(repeated.content).stale

    try:
        yield run, get_pause, resume
    finally:
        if not run.done():
            _ = await flows_client.post(url + "debug", headers=auth_headers_system, json={**session, "action": "stop"})
            _ = await run


@pytest.mark.sandbox_vm
@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.timeout(180)
@pytest.mark.usefixtures("flows_service", "sandbox_services")
async def test_exact_program_pauses_in_guest_and_returns_to_direct_execution(
    di: FlowsDi, signed_tool_actor: str, unique_id: str, language: str,
) -> None:
    document = await snapshot_tool({"tool_id": "calculator"})
    source = tool_source("calculator", language)
    line = next(i for i, text in enumerate(source.splitlines(), 1) if "return " in text)
    document.update(code=source, language=language, tool_id="local_calculator")
    tool = await di.tool_registry.materialize(document)
    assert isinstance(tool, CodeTool) and tool.direct is di.tool_registry.require_builtin("calculator")
    state = workflow_state(flow_id="test-agent", unique_id=unique_id, user_id=signed_tool_actor)
    session = DebugSession(session_id=uuid4(), breakpoints=[line])
    channel = DebugChannel(
        di.node_constructor.redis_client, require_active_company().company_id, signed_tool_actor, session.session_id,
    )
    status = DebugCommand(session_id=session.session_id)
    await channel.start()
    token = active_debug.set(session)
    try:
        # Only the spawned call inherits the debug session.
        run = asyncio.create_task(tool.run({"expression": "7 * 6"}, state))
    finally:
        active_debug.reset(token)
    try:
        async with asyncio.timeout(120):
            while not (pause := (await channel.control(status)).pause):
                assert not run.done(), run.result()
                await asyncio.sleep(0.03)
            assert pause.line == line and pause.remaining_ms > 0
            assert require_json_object(pause.variables["args"])["expression"] == "7 * 6"
            assert any(value.path == ["args", "expression"] and value.status == "value" for value in pause.values)
            _ = await channel.control(DebugCommand(
                session_id=session.session_id, pause_id=pause.pause_id, action="continue",
            ))
            assert await run == "Результат: 42"
    finally:
        if not run.done():
            _ = await channel.control(DebugCommand(session_id=session.session_id, action="stop"))
            _ = await asyncio.gather(run, return_exceptions=True)
        await channel.close()
    assert await tool.run({"expression": "6 * 9"}, state) == "Результат: 54"
    assert tool.program.program_id is None


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.timeout(240)
@pytest.mark.usefixtures("flows_service", "sandbox_services")
async def test_debug_function(
    language: str, flows_client: AsyncClient, auth_headers_system: dict[str, str],
) -> None:
    source = DEBUG_SOURCES[language]
    start = next(i for i, line in enumerate(source.splitlines(), 1) if "20" in line)
    last = next(i for i, line in enumerate(source.splitlines(), 1) if "return" in line)
    payload: JsonObject = {
        "node_type": "code", "node_config": {"language": language, "code": source},
        "state": {"variables": {"ids": [0, False, None], "token": "sensitive"}}, "debug": {"breakpoints": [last]},
    }
    async with debug_session(flows_client, auth_headers_system, payload) as (run, get_pause, resume):
        async with asyncio.timeout(160):
            call_ids: set[UUID] = set()
            for index, action in enumerate(("over", "continue", "continue")):
                pause = await get_pause()
                assert pause.line == (start, start + 1, last)[index], pause
                call_ids.add(pause.call_id)
                assert len(call_ids) == 1
                assert pause.remaining_ms > 0
                entries = {tuple(info.path): info for info in pause.values}
                assert entries["state", "variables", "token"].status == "masked"
                assert entries["state", "variables", "ids", 1].status == "value"
                state = require_json_object(pause.variables["state"])
                assert require_json_object(state["variables"])["ids"] == [0, False, None]
                total = entries["total",]
                if index:
                    assert total.status == "value" and total.type_name
                    assert pause.variables["total"] == 19 + index
                else:
                    assert total.status == "unassigned"
                    assert "total" not in pause.variables
                await resume(pause, action)
            result = await run
            assert result.json()["success"], result.text
            assert result.json()["output_state"]["result"] == 42


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.usefixtures("flows_service", "sandbox_services")
async def test_debug_step_latency(
    language: str, flows_client: AsyncClient, auth_headers_system: dict[str, str], unique_id: str,
) -> None:
    """Measure separate cold/warm starts and 20 round trips, including replay checks."""
    increment = "    total += 1" if language == "python" else "total++" + ("" if language == "go" else ";")
    source = DEBUG_SOURCES[language].replace(increment, "\n".join([increment] * 10))
    source = fresh_source(language, source, unique_id)
    start = next(i for i, line in enumerate(source.splitlines(), 1) if "20" in line)
    payload: JsonObject = {"node_type": "code", "node_config": {"language": language, "code": source}, "state": {}, "debug": {}}
    steps: list[float] = []
    launches: list[float] = []
    calls: set[UUID] = set()
    for launch_limit in (FIRST_START_SECONDS, REPEAT_START_SECONDS):
        begin = perf_counter()
        async with debug_session(flows_client, auth_headers_system, payload) as (run, get_pause, resume):
            async with asyncio.timeout(launch_limit):
                point = await get_pause()
            launches.append(perf_counter() - begin)
            assert launches[-1] < launch_limit
            assert point.line == start and point.call_id not in calls
            calls.add(point.call_id)
            for index in range(10):
                begin = perf_counter()
                async with asyncio.timeout(2):
                    await resume(point, "over")
                    following = await get_pause()
                steps.append(perf_counter() - begin)
                assert following.pause_id != point.pause_id
                assert following.call_id == point.call_id
                assert following.line == start + index + 1
                assert following.variables["total"] == 20 + index
                point = following
            await resume(point, "continue")
            result = await run
            assert result.json()["output_state"]["result"] == 60, result.text
    p95 = sorted(steps)[18]
    record_latency(language, first=launches[0], repeat=launches[1], step_p95=p95, step_max=max(steps))
    assert p95 < 0.75, (language, steps)


@pytest.mark.usefixtures("flows_service", "sandbox_services")
async def test_nested_pages_are_scoped_to_one_pause(
    flows_client: AsyncClient, auth_headers_system: dict[str, str],
) -> None:
    payload: JsonObject = {"node_type": "code", "node_config": {"language": "python", "code": PAGED_SOURCE},
               "state": {}, "debug": {"breakpoints": [4]}}
    async with debug_session(flows_client, auth_headers_system, payload) as (run, get_pause, resume):
        await resume(await get_pause(), "continue")
        point = await get_pause()
        assert point.line == 4 and point.variables["rows"] == []
        rows = next(item for item in point.values if item.path == ["rows"])
        assert rows.size == 210 and rows.status == "value"

        async def fetch(cursor: UUID | None, *, stale: bool = False, **overrides: str) -> DebugPage | None:
            assert cursor
            session_id = require_json_object(payload["debug"])["session_id"]
            body = {"session_id": session_id, "pause_id": str(point.pause_id), "cursor": str(cursor), **overrides}
            response = await flows_client.post("/flows/api/v1/code/debug", headers=auth_headers_system, json=body)
            assert response.status_code == 200 and len(response.content) <= 65536
            assert "never-transmit" not in response.text
            status = DebugStatus.model_validate_json(response.content)
            assert status.stale is stale
            return status.page

        cursor = rows.cursor
        assert await fetch(cursor, stale=True, pause_id=str(uuid4())) is None
        assert await fetch(cursor, stale=True, session_id=str(uuid4())) is None
        items: list[DebugPageEntry] = []
        for count in (64, 64, 64, 18):
            page = await fetch(cursor)
            assert page and page.pause_id == point.pause_id
            assert len(page.values) == count
            items.extend(page.values)
            cursor = page.next_cursor
        assert not cursor
        assert [x.path for x in items] == [["rows", i] for i in range(210)]
        assert items[-1].data == "x" * 230 + "209"
        fields = await fetch(items[155].cursor)
        assert fields
        assert {x.path[-1]: x.data for x in fields.values} == {"secret": "•••", "active": False}
        await resume(point, "continue")
        assert await fetch(rows.cursor, stale=True) is None
        assert (await run).json()["output_state"]["result"] == 210


@pytest.mark.asyncio
async def test_paused_deadline_cleanup_and_billing(
    di: FlowsDi, frontend_di: FrontendDi, unique_id: str, system_user_id: str, sandbox_client: SandboxClient,
) -> None:
    company = f"debug_{unique_id}"
    _ = await Company.set(Company(company_id=company, name=company, owner_user_id=system_user_id, balance=Decimal(0)))
    await set_test_company_member_roles(
        frontend_di.authz_service, company_id=company, user_id=system_user_id, roles=["owner"],
    )
    session = DebugSession(session_id=uuid4())
    context = SandboxActor(system_user_id, unique_id, company_id=company).context()
    owner = DebugChannel(di.redis_client, context.company_id, system_user_id, session.session_id)
    source = CodeValidationRequest(
        kind="node", language="python", context=context, debug=True, entrypoint=None,
        code="def run(args, state):\n    return 42\n", sandbox=function_sandbox_policy(5), wall_time_limit_seconds=5,
        capability_manifest=CapabilityManifest(version="capabilities.v1", capabilities=[]),
    )
    request = await publish_function(source, args={}, state={})
    request.debug = session
    status = DebugCommand(session_id=session.session_id)
    before = (await SandboxMonth.allowance(context.company_id)).remaining_ms
    # This test measures a five-second pause on an isolated company. VM
    # preparation is unbilled and has its own budget in the launch benchmark.
    async with asyncio.timeout(FIRST_START_SECONDS):
        await warm_guest(company, request.program_id)
    assert (await SandboxMonth.allowance(company)).remaining_ms == before
    await owner.start()
    run = asyncio.create_task(sandbox_client.execute(request, timeout=15))
    try:
        async with asyncio.timeout(8):
            while not (pause := (await owner.control(status)).pause):
                assert not run.done(), run.result()
                await asyncio.sleep(0.025)
            assert 0 < pause.remaining_ms <= 5000
            await asyncio.sleep(0.25)
            next_read = (await owner.control(status)).pause
            assert next_read and next_read.pause_id == pause.pause_id
            assert next_read.remaining_ms <= pause.remaining_ms - 200
            reply = await run
        assert reply.status == "failed" and reply.error and reply.error.stage == "timeout", reply
        assert (await owner.control(status)).pause is None
        with pytest.raises(StaleDebugCommand):
            _ = await owner.control(DebugCommand(session_id=session.session_id, action="over", pause_id=pause.pause_id))
        # On cancellation Meter::Charge records the receipt in its own task.
        async with asyncio.timeout(2):
            while (after := (await SandboxMonth.allowance(company)).remaining_ms) == before:
                await asyncio.sleep(0.025)
        # Assignment begins after VM admission, before the pause, and ends at the deadline.
        assert pause.remaining_ms - 100 <= before - after <= 5100, (before, after, pause.remaining_ms)
    finally:
        await owner.close()
        _ = await asyncio.gather(run, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.timeout(360)
async def test_step_ownership_and_replay(
    di: FlowsDi, unique_id: str, system_user_id: str, sandbox_client: SandboxClient,
) -> None:
    session = DebugSession(session_id=uuid4())
    redis = di.node_constructor.redis_client
    context = SandboxActor(system_user_id, unique_id).context()
    owner = DebugChannel(redis, context.company_id, system_user_id, session.session_id)
    source = CodeValidationRequest(
        kind="node", language="python", context=context, debug=True, entrypoint=None,
        code=(
            'def run(args, state):\n    api_key = "hidden"\n'
            '    box = {"title": "a" * 400, "empty": set()}\n'
            '    box["self"] = box\n    return 42\n'
        ),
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
            for line in (2, 3, 4, 5):
                while not (pause := (await owner.control(status)).pause):
                    assert not run.done(), run.result()
                    await asyncio.sleep(0.025)
                assert pause.line == line
                if line >= 3:
                    assert pause.variables["api_key"] == "•••"
                    assert "hidden" not in pause.model_dump_json()
                if line == 5:
                    info = {tuple(value.path): value for value in pause.values}
                    assert info["box", "title"].status == "partial"
                    assert info["box", "empty"].type_name == "set"
                    assert info["box", "empty"].size == 0
                    assert info["box", "self", "self", "self", "self", "self"].status == "partial"
                resume = DebugCommand(session_id=session.session_id, action="over", pause_id=pause.pause_id)
                for company, user in [("other", system_user_id), (context.company_id, "other")]:
                    other = DebugChannel(redis, company, user, session.session_id)
                    assert (await other.control(status)).pause is None
                    with pytest.raises(ValueError, match="Stale"):
                        _ = await other.control(resume)
                _ = await owner.control(resume)
                with pytest.raises(ValueError, match="Stale"):
                    _ = await owner.control(resume)
            reply = await run
            assert reply.status == "completed" and reply.result == 42, reply
            assert reply.state == {"preserved": True}
    finally:
        if not run.done():
            _ = await owner.control(DebugCommand(session_id=session.session_id, action="stop"))
            _ = run.cancel()
            _ = await asyncio.gather(run, return_exceptions=True)
        await owner.close()


@pytest.mark.timeout(180)
@pytest.mark.usefixtures("flows_service", "sandbox_services")
async def test_map_step_into_out_and_stop(
    flows_client: AsyncClient, auth_headers_system: dict[str, str],
) -> None:
    source = (
        "async def run(args, state):\n"
        "    result = double(args['item'])\n"
        "    return result\n"
        "def double(value):\n"
        "    doubled = value * 2\n"
        "    return doubled\n"
    )
    payload: JsonObject = {
        "node_type": "map", "state": {"items": [7, 8]}, "debug": {},
        "node_config": {
            "language": "python", "code": source, "entrypoint": "run", "input_mapping": {"items": "@state:items"},
        },
    }
    async with debug_session(flows_client, auth_headers_system, payload) as (run, get_pause, resume):
        async with asyncio.timeout(150):
            first_call = None
            steps: list[tuple[int, DebugAction]] = [(2, "into"), (5, "out"), (3, "continue"), (2, "stop")]
            for line, action in steps:
                pause = await get_pause()
                assert pause.line == line
                if action == "into":
                    first_call = pause.call_id
                assert (pause.call_id == first_call) == (action != "stop")
                if line == 5:
                    assert pause.stack == ["double", "run"]
                    assert pause.variables["value"] == 7
                if line == 3:
                    assert pause.variables["result"] == 14
                if action == "stop":
                    assert require_json_object(pause.variables["args"])["item"] == 8
                await resume(pause, action)
            result = await run
            assert not result.json()["success"], result.text
            assert "stopped" in result.text


def _typed_source(language: str) -> str:
    """All fixtures carry the same falsy values and integer beyond IEEE-754 precision."""
    if language == "python":
        return (
            "class Record:\n"
            "    @property\n"
            "    def broken(self):\n        raise ValueError('getter invoked')\n"
            "def run(args, state):\n"
            "    box = Record()\n"
            "    box.Values = [0, False, None, '', 9007199254740993, 'PREVIEW']\n"
            "    box.extra = {'a.b': 7}\n"
            "    return 42\n"
        )
    if language in ("javascript", "typescript"):
        return (
            f"{DEBUG_SOURCES[language].splitlines()[0]}\n"
            "const box = {Values: [0, false, null, '', 9007199254740993n, 'PREVIEW', undefined], "
            "extra: {'a.b': 7}, get broken() { throw new Error('getter invoked'); }};\n"
            "const {extra} = box;\n"
            "return extra?.['a.b'] * 6;\n}"
        )
    if language == "go":
        return (
            "func run(args, state map[string]any) (any,error) {\n"
            "box := &struct{ Values []any; Extra map[string]int }{"
            "[]any{0, false, nil, \"\", int64(9007199254740993), \"PREVIEW\"}, map[string]int{\"a.b\":7}}\n"
            "return box.Extra[\"a.b\"] * 6,nil\n}"
        )
    assert language == "csharp"
    return (
        "using System.Threading.Tasks;\nusing System.Collections.Generic;\n"
        "public sealed partial class UserCode {\n"
        "public sealed record Box(object?[] Values) {\n"
        "public int Broken => throw new System.Exception(\"getter invoked\");\n}\n"
        "async Task<object?> run(Dictionary<string,object?> args, Dictionary<string,object?> state) {\n"
        "var box = new Box(new object?[]{0, false, null, \"\", 9007199254740993L, \"PREVIEW\"});\n"
        "await Task.Yield();\n"
        "return 42;\n}\n}"
    )


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.usefixtures("flows_service", "sandbox_services")
async def test_typed_values_never_invoke_getters(
    language: str, flows_client: AsyncClient, auth_headers_system: dict[str, str],
) -> None:
    # A UTF-16 or UTF-8 slice at 256 units splits this symbol. The SDK limit
    # applies to code points, even when the preview ends at a surrogate pair.
    text = "x" * 255 + "🚀more"
    source = _typed_source(language).replace("PREVIEW", text)
    line = next(i for i, text in enumerate(source.splitlines(), 1) if text.lstrip().startswith("return "))
    payload: JsonObject = {
        "node_type": "code", "node_config": {"language": language, "code": source, "entrypoint": "run"},
        "state": {}, "debug": {"breakpoints": [line]},
    }
    async with debug_session(flows_client, auth_headers_system, payload) as (run, get_pause, resume):
        start = await get_pause()
        await resume(start, "continue")
        pause = await get_pause()
        assert pause.line == line and pause.call_id == start.call_id
        entries = {tuple(value.path): value for value in pause.values}
        box = require_json_object(pause.variables["box"])
        values = require_json_array(box["Values"])
        assert values[:5] == [0, False, None, "", "9007199254740993"]
        assert type(values[0]) is int and values[1] is False
        assert entries["box", "Values", 2].status == "value"
        assert entries["box", "Values", 4].status == "numeric"
        assert values[5] == text[:256]
        assert entries["box", "Values", 5].status == "partial"
        if language != "csharp":
            assert box["Extra" if language == "go" else "extra"] == {"a.b": 7}
        if language in ("javascript", "typescript"):
            assert entries["box", "Values", 6].status == "undefined"
            assert entries["box", "broken"].status == "unavailable"
            assert pause.variables["extra"] == {"a.b": 7}
        await resume(pause, "continue")
        result = await run
        assert result.json()["output_state"]["result"] == 42, result.text


@pytest.mark.parametrize("language", CAPABILITY_LANGUAGES)
@pytest.mark.parametrize("node_type", ["code", "map"])
@pytest.mark.parametrize("debug", [False, True])
@pytest.mark.timeout(200)
@pytest.mark.usefixtures("flows_service", "sandbox_services")
async def test_exception_stack_matches_original_source(
    language: str, node_type: str, debug: bool, flows_client: AsyncClient, auth_headers_system: dict[str, str],
) -> None:
    code, lines = EXCEPTION_SOURCES[language]
    config: JsonObject = {"language": language, "code": code, "entrypoint": "run"}
    if node_type == "map":
        config["input_mapping"] = {"items": [0]}
    payload: JsonObject = {"node_type": node_type, "state": {}, "node_config": config}
    url = "/flows/api/v1/code/"
    held = None
    if debug:
        payload["debug"] = {"break_on_exception": True}
        async with debug_session(flows_client, auth_headers_system, payload) as (run, get_pause, resume):
            async with asyncio.timeout(165):
                pause = await get_pause()
                await resume(pause, "continue")
                session = {"session_id": require_json_object(payload["debug"])["session_id"]}
                while True:
                    status = await flows_client.post(url + "debug", headers=auth_headers_system, json=session)
                    assert status.status_code == 200
                    view = DebugStatus.model_validate_json(status.content)
                    assert view.pause is None and view.page is None
                    if view.exception:
                        held = view.exception
                        break
                    assert not run.done(), run.result().text
                    await asyncio.sleep(0.055)
                assert held.call_id == pause.call_id and held.pause_id != pause.pause_id and held.remaining_ms > 0
                rejected = await flows_client.post(
                    url + "debug", headers=auth_headers_system,
                    json={**session, "pause_id": str(held.pause_id), "action": "into"},
                )
                assert DebugStatus.model_validate_json(rejected.content).stale
                await resume(held, "finish")
                response = await run
    else:
        response = await flows_client.post(url + "execute", headers=auth_headers_system, timeout=165, json=payload)
    assert response.status_code == 200, response.text
    result = ExecuteResponse.model_validate_json(response.content)
    assert not result.success and result.failure_count == len(result.failures) == 1, result
    assert result.failures[0].item_index == (0 if node_type == "map" else None)
    error = result.failures[0].error
    if held:
        assert held.error == error
    diag = error.diagnostic
    assert diag and diag.source.revision == "sha256:" + hashlib.sha256(code.encode()).hexdigest(), diag
    assert diag.source.language == language and diag.source.entrypoint == "run"
    frames = [frame for frame in diag.frames if frame.scope == "user"]
    assert [frame.function for frame in frames] == ["inner", "run"], diag
    for frame, expected in zip(frames, lines, strict=True):
        loc = frame.location
        assert loc.kind != "unavailable", diag
        assert (loc.line if loc.kind == "line" else loc.start[0]) == expected, diag
    root = frames[0].location
    if language == "python":
        assert root.kind == "range" and root.start == [6, 26] and root.end == [6, 32], diag
    if language in ("javascript", "typescript"):
        assert root.kind == "point"
        prefix = code.splitlines()[5].split("new Error")[0]
        assert root.start == [6, len(prefix.encode("utf-16-le")) // 2 + 1], diag
        assert frames[0].role == "creation"


@pytest.mark.usefixtures("flows_service", "sandbox_services")
async def test_map_partial_failures_keep_indices_and_do_not_leak_into_state(
    flows_client: AsyncClient, auth_headers_system: dict[str, str],
) -> None:
    body = await flows_client.post("/flows/api/v1/code/execute", headers=auth_headers_system, timeout=160, json={
        "node_type": "map", "state": {"items": [1, 0, 3, 0]},
        "node_config": {"language": "python", "code": "def run(args, state):\n    return 3 / args['item']",
                        "entrypoint": "run", "input_mapping": {"items": "@state:items"},
                        "failure_policy": "collect_errors"},
    })
    result = ExecuteResponse.model_validate_json(body.content)
    assert result.success and result.failure_count == 2, result
    assert [failure.item_index for failure in result.failures] == [1, 3]
    assert all(f.error.diagnostic and f.error.diagnostic.frames[0].function == "run" for f in result.failures)
    assert result.output_state and "diagnostic" not in str(result.output_state)


@pytest.mark.usefixtures("flows_service", "sandbox_services")
async def test_source_error_has_a_verified_build_position(
    flows_client: AsyncClient, auth_headers_system: dict[str, str],
) -> None:
    code = "\n\ndef run(args, state):\n    return 5 + )\n"
    body = await flows_client.post("/flows/api/v1/code/validate", headers=auth_headers_system, json={
        "code": code, "language": "python", "entrypoint": "run", "kind": "node",
    })
    result = ValidateResponse.model_validate_json(body.content)
    assert not result.valid and result.execution_error, result
    diag = result.execution_error.diagnostic
    assert diag and diag.kind == "build" and diag.source.revision == "sha256:" + hashlib.sha256(code.encode()).hexdigest()
    loc = diag.frames[0].location
    assert loc.kind == "point" and loc.start[0] == 4
