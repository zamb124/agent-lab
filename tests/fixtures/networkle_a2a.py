"""Однократный вызов NETWORKLE через A2A 1.0 и штатную обработку результата в idle_worker."""

import asyncio
from collections.abc import AsyncGenerator, Awaitable, Callable
from contextlib import asynccontextmanager
from uuid import uuid4

import pytest
from aiohttp import web

import apps.networkle.services.entity_service as entity_service_module
from core.a2a.pending_call import PlatformA2APendingCall
from core.a2a.submit import A2ACallPending
from core.config.models import ServerConfig
from core.logging import enter_request_scope, exit_request_scope
from core.types import JsonObject, parse_json_object
from tests.fixtures.aiohttp_ephemeral import ephemeral_web_server


def _skill_rpc_app(data: JsonObject, seen: list[JsonObject] | None = None) -> web.Application:
    async def rpc(request: web.Request) -> web.Response:
        raw = parse_json_object(await request.read(), "skill request")
        assert request.headers["A2A-Version"] == "1.0"
        assert raw["method"] == "SendMessage"
        if seen is not None:
            seen.append(raw)
        params = raw["params"]
        assert isinstance(params, dict)
        message = params["message"]
        assert isinstance(message, dict)
        task = {
            "id": message["taskId"],
            "contextId": message["contextId"],
            "status": {"state": "TASK_STATE_COMPLETED"},
            "artifacts": [{"artifactId": "a1", "parts": [{"data": data}]}],
        }
        return web.json_response({"jsonrpc": "2.0", "id": raw["id"], "result": {"task": task}})

    app = web.Application()
    _ = app.router.add_post("/flows/api/v1/networkle", rpc)
    return app


@asynccontextmanager
async def networkle_skill_endpoint(
    monkeypatch: pytest.MonkeyPatch,
    skill_data: JsonObject,
    seen: list[JsonObject] | None = None,
) -> AsyncGenerator[None]:
    run_nonce = str(uuid4())
    async with ephemeral_web_server(_skill_rpc_app(skill_data, seen)) as base_url:
        with monkeypatch.context() as patch:
            patch.setattr(entity_service_module, "a2a_resume_nonce", lambda: run_nonce)
            # ASGI requests can swap the active settings instance between retrieval and dispatch.
            # Keep the ephemeral Flows endpoint bound for the lifetime of this RPC only.
            patch.setattr(ServerConfig, "get_flows_service_url", lambda _server: base_url)
            scope = enter_request_scope(request_id=run_nonce, trace_id=run_nonce, service_name="networkle")
            try:
                yield
            finally:
                exit_request_scope(scope)


async def resume_networkle_skill[T, **P](
    compute: Callable[P, Awaitable[T]], *args: P.args, **kwargs: P.kwargs
) -> T:
    """Для одной порции данных ожидаем ровно один SendMessage и один resume."""
    with pytest.raises(A2ACallPending) as parked:
        _ = await compute(*args, **kwargs)
    async with asyncio.timeout(10):
        while True:
            row = await PlatformA2APendingCall.pending_by_id(parked.value.a2a_task_id)
            assert row is not None
            if row.result_payload is not None:
                break
            await asyncio.sleep(0.05)
    return await compute(*args, **kwargs)
