"""Live Centrifugo RPC + REST identity для всех WORKTRACKER_OPERATIONS.

Hop как у SPA: SESSION JWT → Centrifugo :19000 `platform.event` → bus :9025
→ `POST /worktracker/api/internal/realtime/command` → тот же `op_*`.
REST — Granian :9021. После RPC — `GET /realtime/api/v1/events/{id}/terminal`.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

import pytest
from httpx2 import AsyncClient

from apps.worktracker.realtime.command_router import WORKTRACKER_OPERATIONS
from core.types import JsonObject, JsonValue, require_json_object
from tests.realtime.contracts import (
    CommandResult,
    CommandSession,
    RestMirror,
    event_payload,
    expect_json,
    str_field,
)
from tests.worktracker.helpers.builders import (
    build_board_payload,
    build_manual_work_item_payload,
    build_queue_payload,
)

_API = "/worktracker/api/v1"
_PATH_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
_VOLATILE_KEYS = frozenset(
    {
        "work_item_id",
        "board_id",
        "work_queue_id",
        "comment_id",
        "work_queue_slug",
        "created_at",
        "updated_at",
        "request_id",
        "trace_id",
        "service",
        "observability",
    }
)

CompareMode = Literal["exact", "normalized", "summary", "named_slug"]
PayloadStrategy = Literal["body_minus_path", "query", "none"]
SetupFn = Callable[["LiveCtx"], Awaitable[JsonObject]]


@dataclass(frozen=True)
class OpCase:
    rest: RestMirror[PayloadStrategy]
    setup: SetupFn
    same_resource: bool
    compare: CompareMode


@dataclass
class LiveCtx:
    client: AsyncClient
    headers: dict[str, str]
    unique_id: str
    suffix: str
    system_user_id: str
    system_user2_id: str
    marker: str | None = None


_normalize = CommandResult(_VOLATILE_KEYS, re.compile(r"-(?:ws|rest)\Z")).normalize


async def _create_queue(ctx: LiveCtx) -> JsonObject:
    payload = build_queue_payload(f"{ctx.unique_id}-{ctx.suffix}", name=f"Live queue {ctx.unique_id}")
    response = await ctx.client.post(
        f"{_API}/work-queues",
        headers=ctx.headers,
        json=payload,
    )
    body = expect_json(response, ok=(201,), label="create_queue")
    ctx.marker = payload["slug"]
    return body


async def _create_board(ctx: LiveCtx) -> JsonObject:
    namespace = f"ns-{ctx.unique_id}"
    response = await ctx.client.post(
        f"{_API}/boards",
        headers=ctx.headers,
        json=build_board_payload(ctx.unique_id, namespace=namespace, name=f"Live board {ctx.unique_id}"),
    )
    body = expect_json(response, ok=(201,), label="create_board")
    ctx.marker = namespace
    return body


async def _create_item(ctx: LiveCtx, extra: JsonObject | None = None) -> JsonObject:
    payload = build_manual_work_item_payload(ctx.unique_id, title=f"Live item {ctx.unique_id}-{ctx.suffix}")
    if extra is not None:
        payload.update(extra)
    response = await ctx.client.post(f"{_API}/work-items", headers=ctx.headers, json=payload)
    return expect_json(response, ok=(201,), label="create_item")


async def _setup_items_list(ctx: LiveCtx) -> JsonObject:
    namespace = f"ns-list-{ctx.unique_id}"
    _ = await _create_item(ctx, {"namespace": namespace})
    ctx.marker = namespace
    return {"namespace": namespace, "created_by_me": True, "limit": 200, "offset": 0}


async def _setup_mine_summary(ctx: LiveCtx) -> JsonObject:
    _ = await _create_item(ctx)
    return {}


async def _setup_item_id(ctx: LiveCtx) -> JsonObject:
    item = await _create_item(ctx)
    return {"work_item_id": str_field(item, "work_item_id")}


async def _setup_item_create(ctx: LiveCtx) -> JsonObject:
    return {"title": f"Created {ctx.unique_id}-{ctx.suffix}"}


async def _setup_item_update(ctx: LiveCtx) -> JsonObject:
    item = await _create_item(ctx)
    return {
        "work_item_id": str_field(item, "work_item_id"),
        "title": f"Renamed {ctx.unique_id}",
        "description": "live-update",
    }


async def _setup_item_assign(ctx: LiveCtx) -> JsonObject:
    item = await _create_item(ctx)
    return {
        "work_item_id": str_field(item, "work_item_id"),
        "assignment": {"assignee_kind": "users", "user_ids": [ctx.system_user2_id]},
    }


async def _setup_item_move(ctx: LiveCtx) -> JsonObject:
    board = await _create_board(ctx)
    item = await _create_item(
        ctx,
        {
            "board_id": str_field(board, "board_id"),
            "board_column_id": "todo",
        },
    )
    return {"work_item_id": str_field(item, "work_item_id"), "board_column_id": "done"}


async def _setup_item_claim(ctx: LiveCtx) -> JsonObject:
    queue = await _create_queue(ctx)
    item = await _create_item(
        ctx,
        {"assignment": {"assignee_kind": "queue", "work_queue_id": str_field(queue, "work_queue_id")}},
    )
    return {"work_item_id": str_field(item, "work_item_id")}


async def _setup_item_comment(ctx: LiveCtx) -> JsonObject:
    item = await _create_item(ctx)
    return {"work_item_id": str_field(item, "work_item_id"), "text": f"note {ctx.unique_id}"}


async def _setup_item_comments_list(ctx: LiveCtx) -> JsonObject:
    item = await _create_item(ctx)
    work_item_id = str_field(item, "work_item_id")
    added = await ctx.client.post(
        f"{_API}/work-items/{work_item_id}/comments",
        headers=ctx.headers,
        json={"text": f"listed {ctx.unique_id}"},
    )
    _ = expect_json(added, ok=(201,), label="add_comment")
    return {"work_item_id": work_item_id}


async def _setup_item_complete(ctx: LiveCtx) -> JsonObject:
    item = await _create_item(ctx)
    return {
        "work_item_id": str_field(item, "work_item_id"),
        "resolution_id": f"resolution-{ctx.unique_id}",
        "resolution_text": f"done {ctx.unique_id}",
    }


async def _setup_boards_list(ctx: LiveCtx) -> JsonObject:
    board = await _create_board(ctx)
    namespace = str_field(board, "namespace")
    ctx.marker = namespace
    return {"namespace": namespace, "limit": 200, "offset": 0}


async def _setup_board_get(ctx: LiveCtx) -> JsonObject:
    board = await _create_board(ctx)
    return {"board_id": str_field(board, "board_id")}


async def _setup_board_create(ctx: LiveCtx) -> JsonObject:
    return {
        "name": f"Created board {ctx.unique_id}",
        "namespace": f"ns-create-{ctx.unique_id}-{ctx.suffix}",
        "columns": [
            {"board_column_id": "todo", "label": "To do", "state": "open", "position": 0},
            {"board_column_id": "done", "label": "Done", "state": "done", "position": 1},
        ],
    }


async def _setup_board_update(ctx: LiveCtx) -> JsonObject:
    board = await _create_board(ctx)
    return {
        "board_id": str_field(board, "board_id"),
        "name": f"Renamed board {ctx.unique_id}",
    }


async def _setup_queues_list(ctx: LiveCtx) -> JsonObject:
    _ = await _create_queue(ctx)
    return {"limit": 200, "offset": 0}


async def _setup_queue_create(ctx: LiveCtx) -> JsonObject:
    slug = f"qc-{ctx.unique_id}-{ctx.suffix}"
    ctx.marker = slug
    return {"name": f"Created queue {ctx.unique_id}", "slug": slug}


async def _setup_queue_update(ctx: LiveCtx) -> JsonObject:
    queue = await _create_queue(ctx)
    return {
        "work_queue_id": str_field(queue, "work_queue_id"),
        "name": f"Renamed queue {ctx.unique_id}",
        "description": "live-queue",
    }


async def _setup_queue_id(ctx: LiveCtx) -> JsonObject:
    queue = await _create_queue(ctx)
    return {"work_queue_id": str_field(queue, "work_queue_id")}


async def _setup_member_add(ctx: LiveCtx) -> JsonObject:
    queue = await _create_queue(ctx)
    return {
        "work_queue_id": str_field(queue, "work_queue_id"),
        "member": {"actor_kind": "user", "user_id": ctx.system_user2_id},
        "role": "member",
    }


async def _setup_member_remove(ctx: LiveCtx) -> JsonObject:
    queue = await _create_queue(ctx)
    work_queue_id = str_field(queue, "work_queue_id")
    added = await ctx.client.post(
        f"{_API}/work-queues/{work_queue_id}/members",
        headers=ctx.headers,
        json={"member": {"actor_kind": "user", "user_id": ctx.system_user2_id}, "role": "member"},
    )
    _ = expect_json(added, ok=(201,), label="add_member")
    return {
        "work_queue_id": work_queue_id,
        "member": {"actor_kind": "user", "user_id": ctx.system_user2_id},
    }


_CASES: dict[str, OpCase] = {
    "worktracker/work_items/list_requested": OpCase(
        RestMirror("GET", f"{_API}/work-items", "query"),
        _setup_items_list,
        True,
        "exact",
    ),
    "worktracker/work_items/mine_summary_requested": OpCase(
        RestMirror("GET", f"{_API}/work-items/mine/summary", "none"),
        _setup_mine_summary,
        True,
        "summary",
    ),
    "worktracker/work_items/item_requested": OpCase(
        RestMirror("GET", f"{_API}/work-items/{{work_item_id}}", "none"),
        _setup_item_id,
        True,
        "exact",
    ),
    "worktracker/work_items/create_requested": OpCase(
        RestMirror("POST", f"{_API}/work-items", "body_minus_path"),
        _setup_item_create,
        False,
        "normalized",
    ),
    "worktracker/work_items/update_requested": OpCase(
        RestMirror("PATCH", f"{_API}/work-items/{{work_item_id}}", "body_minus_path"),
        _setup_item_update,
        False,
        "normalized",
    ),
    "worktracker/work_items/assign_requested": OpCase(
        RestMirror("POST", f"{_API}/work-items/{{work_item_id}}/assign", "body_minus_path"),
        _setup_item_assign,
        False,
        "normalized",
    ),
    "worktracker/work_items/move_requested": OpCase(
        RestMirror("POST", f"{_API}/work-items/{{work_item_id}}/move", "body_minus_path"),
        _setup_item_move,
        False,
        "normalized",
    ),
    "worktracker/work_items/claim_requested": OpCase(
        RestMirror("POST", f"{_API}/work-items/{{work_item_id}}/claim", "none"),
        _setup_item_claim,
        False,
        "normalized",
    ),
    "worktracker/work_items/comment_requested": OpCase(
        RestMirror("POST", f"{_API}/work-items/{{work_item_id}}/comments", "body_minus_path"),
        _setup_item_comment,
        False,
        "normalized",
    ),
    "worktracker/work_items/comments_list_requested": OpCase(
        RestMirror("GET", f"{_API}/work-items/{{work_item_id}}/comments", "none"),
        _setup_item_comments_list,
        True,
        "exact",
    ),
    "worktracker/work_items/complete_requested": OpCase(
        RestMirror("POST", f"{_API}/work-items/{{work_item_id}}/complete", "body_minus_path"),
        _setup_item_complete,
        False,
        "normalized",
    ),
    "worktracker/work_items/cancel_requested": OpCase(
        RestMirror("POST", f"{_API}/work-items/{{work_item_id}}/cancel", "none"),
        _setup_item_id,
        False,
        "normalized",
    ),
    "worktracker/boards/list_requested": OpCase(
        RestMirror("GET", f"{_API}/boards", "query"),
        _setup_boards_list,
        True,
        "exact",
    ),
    "worktracker/boards/item_requested": OpCase(
        RestMirror("GET", f"{_API}/boards/{{board_id}}", "none"),
        _setup_board_get,
        True,
        "exact",
    ),
    "worktracker/boards/create_requested": OpCase(
        RestMirror("POST", f"{_API}/boards", "body_minus_path"),
        _setup_board_create,
        False,
        "normalized",
    ),
    "worktracker/boards/update_requested": OpCase(
        RestMirror("PATCH", f"{_API}/boards/{{board_id}}", "body_minus_path"),
        _setup_board_update,
        False,
        "normalized",
    ),
    "worktracker/work_queues/list_requested": OpCase(
        RestMirror("GET", f"{_API}/work-queues", "query"),
        _setup_queues_list,
        True,
        "named_slug",
    ),
    "worktracker/work_queues/create_requested": OpCase(
        RestMirror("POST", f"{_API}/work-queues", "body_minus_path"),
        _setup_queue_create,
        False,
        "normalized",
    ),
    "worktracker/work_queues/update_requested": OpCase(
        RestMirror("PATCH", f"{_API}/work-queues/{{work_queue_id}}", "body_minus_path"),
        _setup_queue_update,
        False,
        "normalized",
    ),
    "worktracker/work_queues/remove_requested": OpCase(
        RestMirror("DELETE", f"{_API}/work-queues/{{work_queue_id}}", "none"),
        _setup_queue_id,
        False,
        "normalized",
    ),
    "worktracker/work_queues/members_list_requested": OpCase(
        RestMirror("GET", f"{_API}/work-queues/{{work_queue_id}}/members", "none"),
        _setup_queue_id,
        True,
        "exact",
    ),
    "worktracker/work_queues/member_add_requested": OpCase(
        RestMirror("POST", f"{_API}/work-queues/{{work_queue_id}}/members", "body_minus_path"),
        _setup_member_add,
        False,
        "normalized",
    ),
    "worktracker/work_queues/member_remove_requested": OpCase(
        RestMirror("POST", f"{_API}/work-queues/{{work_queue_id}}/members/remove", "body_minus_path"),
        _setup_member_remove,
        False,
        "normalized",
    ),
}


async def _rest_command(
    *,
    client: AsyncClient,
    headers: dict[str, str],
    rest: RestMirror[PayloadStrategy],
    payload: JsonObject,
) -> JsonObject:
    path_params: dict[str, str] = {}
    for match in _PATH_PLACEHOLDER.finditer(rest.url):
        key = match.group(1)
        path_params[key] = str_field(payload, key)
    url = rest.url.format(**path_params)
    json_body: JsonObject | None = None
    query: dict[str, str | int | float | bool] | None = None
    if rest.strategy == "body_minus_path":
        body: JsonObject = {k: v for k, v in payload.items() if k not in path_params and v is not None}
        json_body = body if body else None
    elif rest.strategy == "query":
        query = {}
        for key, value in payload.items():
            if value is not None:
                assert isinstance(value, str | int | float | bool)
                query[key] = value
    elif rest.strategy == "none":
        pass
    else:
        raise AssertionError(f"unknown REST strategy {rest.strategy!r}")
    response = await client.request(
        rest.method,
        url,
        headers=headers,
        json=json_body,
        params=query,
    )
    return expect_json(
        response,
        ok=(200, 201, 204),
        label=f"REST {rest.method} {url}",
    )


def _assert_compare(
    *,
    mode: CompareMode,
    ws_result: JsonObject,
    rest_result: JsonObject,
    marker: str | None,
    canonical_type: str,
) -> None:
    if mode == "exact":
        assert ws_result == rest_result, (
            f"WS != REST для {canonical_type}\nWS: {ws_result}\nREST: {rest_result}"
        )
        return
    if mode == "normalized":
        assert _normalize(ws_result) == _normalize(rest_result), (
            f"WS != REST для {canonical_type}\nWS: {ws_result}\nREST: {rest_result}"
        )
        return
    if mode == "summary":
        for body in (ws_result, rest_result):
            count = body.get("assigned_open_count")
            assert isinstance(count, int)
            assert isinstance(body.get("queue_inbox_count"), int)
            assert isinstance(body.get("work_queue_ids"), list)
            assert count >= 1
        return
    if mode == "named_slug":
        if not isinstance(marker, str) or not marker:
            raise AssertionError("named_slug compare requires queue slug marker")
        ws_items = ws_result.get("items")
        rest_items = rest_result.get("items")
        if not isinstance(ws_items, list) or not isinstance(rest_items, list):
            raise AssertionError(f"{canonical_type}: list payload must have items[]")
        ws_row = _row_by_slug(ws_items, marker)
        rest_row = _row_by_slug(rest_items, marker)
        assert ws_row == rest_row, (
            f"WS != REST queue row для {canonical_type}\nWS: {ws_row}\nREST: {rest_row}"
        )
        return


def _row_by_slug(items: list[JsonValue], slug: str) -> JsonObject:
    matched: list[JsonObject] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("work_queue_slug") == slug:
            matched.append(require_json_object(item, "queue.row"))
    if len(matched) != 1:
        raise AssertionError(f"expected one queue with slug {slug!r}, got {len(matched)}")
    return matched[0]


def test_every_worktracker_operation_has_live_case() -> None:
    missing = sorted(set(WORKTRACKER_OPERATIONS) - set(_CASES))
    extra = sorted(set(_CASES) - set(WORKTRACKER_OPERATIONS))
    assert not missing, f"нет live-кейса для {missing}"
    assert not extra, f"лишние live-кейсы {extra}"


@pytest.mark.asyncio
@pytest.mark.timeout(30)
@pytest.mark.parametrize("canonical_type", sorted(_CASES))
async def test_worktracker_op_ws_rest_identical(
    canonical_type: str,
    worktracker_http_service: None,
    realtime_service: None,
    worktracker_client_http: AsyncClient,
    system_commands: CommandSession,
    system_user2_id: str,
    unique_id: str,
) -> None:
    _ = worktracker_http_service, realtime_service
    case = _CASES[canonical_type]
    ws_ctx = LiveCtx(
        client=worktracker_client_http,
        headers=system_commands.principal.headers,
        unique_id=unique_id,
        suffix="ws",
        system_user_id=system_commands.principal.user_id,
        system_user2_id=system_user2_id,
    )
    ws_payload = await case.setup(ws_ctx)
    ws_event = await system_commands.send(
        timeout_sec=15.0,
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
            client=worktracker_client_http,
            headers=system_commands.principal.headers,
            unique_id=unique_id,
            suffix="rest",
            system_user_id=system_commands.principal.user_id,
            system_user2_id=system_user2_id,
        )
        rest_payload = await case.setup(rest_ctx)
        rest_marker = rest_ctx.marker
    rest_result = await _rest_command(
        client=worktracker_client_http,
        headers=system_commands.principal.headers,
        rest=case.rest,
        payload=rest_payload,
    )
    if canonical_type == "worktracker/work_items/complete_requested":
        for result in (ws_result, rest_result):
            assert require_json_object(result["resolution"])["resolution_id"] == ws_payload["resolution_id"]
        # Новая команда с тем же текстом не подменяет подтверждение первого хода.
        repeated = await _rest_command(
            client=worktracker_client_http,
            headers=system_commands.principal.headers,
            rest=case.rest,
            payload={**rest_payload, "resolution_id": str(uuid.uuid4())},
        )
        assert repeated["resolution"] == rest_result["resolution"]
    _assert_compare(
        mode=case.compare,
        ws_result=ws_result,
        rest_result=rest_result,
        marker=rest_marker,
        canonical_type=canonical_type,
    )


@pytest.mark.asyncio
@pytest.mark.timeout(30)
async def test_worktracker_get_missing_failed_terminal(
    worktracker_http_service: None,
    realtime_service: None,
    system_commands: CommandSession,
    unique_id: str,
) -> None:
    _ = worktracker_http_service, realtime_service
    event = await system_commands.send(
        timeout_sec=15.0,
        canonical_type="worktracker/work_items/item_requested",
        payload={"work_item_id": f"wi_missing_{unique_id}"},
    )
    assert event["type"] == "worktracker/work_items/item_failed"
    payload = event_payload(event)
    assert payload["error_code"] == "not_found"


@pytest.mark.asyncio
@pytest.mark.timeout(30)
async def test_worktracker_create_empty_payload_failed_terminal(
    worktracker_http_service: None,
    realtime_service: None,
    system_commands: CommandSession,
) -> None:
    _ = worktracker_http_service, realtime_service
    event = await system_commands.send(
        timeout_sec=15.0,
        canonical_type="worktracker/work_items/create_requested",
        payload={},
    )
    assert event["type"] == "worktracker/work_items/create_failed"
    payload = event_payload(event)
    assert payload["error_code"] == "ws_invalid_payload"
