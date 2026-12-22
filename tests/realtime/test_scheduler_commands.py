"""Live Centrifugo RPC + REST identity для всех SCHEDULER_OPERATIONS.

Hop как у SPA: SESSION JWT → Centrifugo :19000 `platform.event` → bus :9025
→ `POST /scheduler/api/internal/realtime/command` → тот же `op_*`. REST — Granian :9006.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

import pytest
from httpx2 import AsyncClient

from apps.scheduler.realtime.command_router import SCHEDULER_OPERATIONS
from core.types import JsonObject
from tests.realtime.contracts import (
    CommandResult,
    CommandSession,
    RestMirror,
    event_payload,
    expect_json,
    query_params,
    row_by_marker,
)

_API = "/scheduler/api/v1"
_PATH_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
_TRANSPORT_MARKER = re.compile(r"-(?:ws|rest)-")
# Идентификаторы и время расписания различаются между двумя созданными записями
# и между двумя вызовами (next_run_at/updated_at пересчитываются на каждой мутации).
_VOLATILE_KEYS = frozenset(
    {
        "schedule_task_id",
        "schedule_id",
        "created_at",
        "updated_at",
        "next_run_at",
        "last_run_at",
        "run_at",
        "payload",
        "present",
        "raw",
        "time",
        "labels",
    }
)

PayloadStrategy = Literal["body", "query", "none"]
CompareMode = Literal["normalized", "marker_row"]
SetupFn = Callable[["LiveCtx"], Awaitable[JsonObject]]


@dataclass
class LiveCtx:
    client: AsyncClient
    headers: dict[str, str]
    unique_id: str
    suffix: str
    marker: str | None = None


@dataclass(frozen=True)
class OpCase:
    rest: RestMirror[PayloadStrategy]
    setup: SetupFn
    same_resource: bool
    compare: CompareMode = "normalized"


def _create_body(ctx: LiveCtx) -> JsonObject:
    """Годовой cron на существующую idle-задачу: за время теста не сработает.

    Маркер транспорта — в payload: `task_name` обязан быть зарегистрированной задачей,
    а очередь — зарегистрированным broker'ом (`scheduler_broker_for_queue`).
    """
    return {
        "target_service": "idle_worker",
        "task_name": "payment_sync_tick",
        "queue_name": "idle",
        "schedule_type": "cron",
        "cron": "0 0 1 1 *",
        "timezone": "UTC",
        "payload": {"live_marker": f"live-scheduler-{ctx.suffix}-{ctx.unique_id}"},
    }


async def _create_schedule(ctx: LiveCtx) -> str:
    response = await ctx.client.post(f"{_API}/schedules", headers=ctx.headers, json=_create_body(ctx))
    created = expect_json(response, ok=(200,), label="create schedule")
    schedule_task_id = created["schedule_task_id"]
    if not isinstance(schedule_task_id, str):
        raise AssertionError("schedule_task_id is required")
    return schedule_task_id


async def _setup_create(ctx: LiveCtx) -> JsonObject:
    return _create_body(ctx)


async def _setup_list(ctx: LiveCtx) -> JsonObject:
    ctx.marker = await _create_schedule(ctx)
    return {"task_name": "payment_sync_tick", "limit": 500, "offset": 0}


async def _setup_task_id(ctx: LiveCtx) -> JsonObject:
    return {"schedule_task_id": await _create_schedule(ctx)}


async def _setup_paused_task_id(ctx: LiveCtx) -> JsonObject:
    schedule_task_id = await _create_schedule(ctx)
    paused = await ctx.client.post(f"{_API}/schedules/{schedule_task_id}/pause", headers=ctx.headers)
    _ = expect_json(paused, ok=(200,), label="pause schedule")
    return {"schedule_task_id": schedule_task_id}


_CASES: dict[str, OpCase] = {
    "scheduler/schedule_tasks/create_requested": OpCase(
        RestMirror("POST", f"{_API}/schedules", "body"), _setup_create, False
    ),
    "scheduler/schedule_tasks/list_requested": OpCase(
        RestMirror("GET", f"{_API}/schedules", "query"), _setup_list, True, "marker_row"
    ),
    "scheduler/schedule_tasks/item_requested": OpCase(
        RestMirror("GET", f"{_API}/schedules/{{schedule_task_id}}", "none"), _setup_task_id, True
    ),
    "scheduler/schedule_tasks/pause_requested": OpCase(
        RestMirror("POST", f"{_API}/schedules/{{schedule_task_id}}/pause", "none"), _setup_task_id, False
    ),
    "scheduler/schedule_tasks/resume_requested": OpCase(
        RestMirror("POST", f"{_API}/schedules/{{schedule_task_id}}/resume", "none"), _setup_paused_task_id, False
    ),
    "scheduler/schedule_tasks/cancel_requested": OpCase(
        RestMirror("POST", f"{_API}/schedules/{{schedule_task_id}}/cancel", "none"), _setup_task_id, False
    ),
    "scheduler/schedule_tasks/run_now_requested": OpCase(
        RestMirror("POST", f"{_API}/schedules/{{schedule_task_id}}/run-now", "none"), _setup_task_id, False
    ),
    "scheduler/schedule_tasks/redis_snapshot_requested": OpCase(
        RestMirror("GET", f"{_API}/schedules/{{schedule_task_id}}/redis", "none"), _setup_task_id, True
    ),
}


_normalize = CommandResult(_VOLATILE_KEYS, _TRANSPORT_MARKER, "-x-").normalize


async def _rest_command(
    *, client: AsyncClient, headers: dict[str, str], rest: RestMirror[PayloadStrategy], payload: JsonObject
) -> JsonObject:
    path_params = {key: str(payload[key]) for key in _PATH_PLACEHOLDER.findall(rest.url)}
    url = rest.url.format(**path_params)
    json_body: JsonObject | None = None
    query = None
    if rest.strategy == "body":
        json_body = payload
    elif rest.strategy == "query":
        query = query_params(payload, path_params)
    response = await client.request(rest.method, url, headers=headers, json=json_body, params=query)
    return expect_json(response, ok=(200, 201, 202), label=f"REST {rest.method} {url}")


def test_every_scheduler_operation_has_live_case() -> None:
    missing = sorted(set(SCHEDULER_OPERATIONS) - set(_CASES))
    extra = sorted(set(_CASES) - set(SCHEDULER_OPERATIONS))
    assert not missing, f"нет live-кейса для {missing}"
    assert not extra, f"лишние live-кейсы {extra}"


@pytest.mark.asyncio
@pytest.mark.timeout(60)
@pytest.mark.parametrize("canonical_type", sorted(_CASES))
async def test_scheduler_op_ws_rest_identical(
    canonical_type: str,
    scheduler_service: None,
    realtime_service: None,
    scheduler_client_http: AsyncClient,
    system_commands: CommandSession,
    unique_id: str,
) -> None:
    _ = scheduler_service, realtime_service
    case = _CASES[canonical_type]
    ws_ctx = LiveCtx(client=scheduler_client_http, headers=system_commands.principal.headers, unique_id=unique_id, suffix="ws")
    ws_payload = await case.setup(ws_ctx)
    ws_event = await system_commands.send(
        canonical_type=canonical_type,
        payload=ws_payload,
    )
    assert str(ws_event["type"]).endswith("_succeeded"), (
        f"WS {canonical_type} вернул {ws_event['type']}: {ws_event.get('payload')}"
    )
    ws_result = event_payload(ws_event)
    if case.same_resource:
        rest_payload = ws_payload
        rest_marker = ws_ctx.marker
    else:
        rest_ctx = LiveCtx(
            client=scheduler_client_http, headers=system_commands.principal.headers, unique_id=unique_id, suffix="rest"
        )
        rest_payload = await case.setup(rest_ctx)
        rest_marker = rest_ctx.marker
    rest_result = await _rest_command(
        client=scheduler_client_http, headers=system_commands.principal.headers, rest=case.rest, payload=rest_payload
    )
    if case.compare == "marker_row":
        if rest_marker is None:
            raise AssertionError("marker_row compare requires marker")
        assert _normalize(row_by_marker(ws_result, "schedule_task_id", rest_marker)) == _normalize(
            row_by_marker(rest_result, "schedule_task_id", rest_marker)
        ), f"WS != REST row для {canonical_type}"
        return
    assert _normalize(ws_result) == _normalize(rest_result), (
        f"WS != REST для {canonical_type}\nWS: {ws_result}\nREST: {rest_result}"
    )
