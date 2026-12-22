"""Live Centrifugo RPC + REST identity для всех SECRETS_OPERATIONS.

Hop как у SPA: SESSION JWT → Centrifugo :19000 `platform.event` → bus :9025
→ `POST /secrets/api/internal/realtime/command` → тот же `op_*`. REST — Granian :9022.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

import pytest
from httpx2 import AsyncClient

from apps.secrets.realtime.command_router import SECRETS_OPERATIONS
from core.types import JsonObject, require_json_object
from tests.realtime.contracts import (
    CommandResult,
    CommandSession,
    RestMirror,
    event_payload,
    expect_json,
    query_params,
    row_by_marker,
)

_API = "/secrets/api/v1"
_PATH_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")
_TRANSPORT_MARKER = re.compile(r"_(?:WS|REST)_")
_VOLATILE_KEYS = frozenset({"created_at", "updated_at", "created_by", "version"})

PayloadStrategy = Literal["body", "body_minus_path", "query", "none"]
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


def _variable_key(ctx: LiveCtx) -> str:
    return f"LIVE_{ctx.suffix.upper()}_{ctx.unique_id.upper()}"


def _write_body(variable_key: str) -> JsonObject:
    return {
        "variable_key": variable_key,
        "payload": {"base": {"value_kind": "static", "value": "live"}, "scopes": []},
        "secret": False,
        "scope": "agent",
        "title": "Live variable",
        "description": "identity test",
    }


async def _create_variable(ctx: LiveCtx, variable_key: str) -> JsonObject:
    response = await ctx.client.post(f"{_API}/variables", headers=ctx.headers, json=_write_body(variable_key))
    return expect_json(response, ok=(200,), label="create variable")


async def _setup_list(ctx: LiveCtx) -> JsonObject:
    key = _variable_key(ctx)
    _ = await _create_variable(ctx, key)
    ctx.marker = key
    return {"limit": 1000, "offset": 0}


async def _setup_key(ctx: LiveCtx) -> JsonObject:
    key = _variable_key(ctx)
    _ = await _create_variable(ctx, key)
    return {"variable_key": key}


async def _setup_versions(ctx: LiveCtx) -> JsonObject:
    key = _variable_key(ctx)
    _ = await _create_variable(ctx, key)
    return {"variable_key": key, "limit": 50, "offset": 0}


async def _setup_create(ctx: LiveCtx) -> JsonObject:
    return _write_body(_variable_key(ctx))


async def _setup_resolve(ctx: LiveCtx) -> JsonObject:
    _ = ctx
    return {"namespace": None, "channel": "identity"}


_CASES: dict[str, OpCase] = {
    "secrets/variables/list_requested": OpCase(
        RestMirror("GET", f"{_API}/variables", "query"), _setup_list, True, "marker_row"
    ),
    "secrets/variables/item_requested": OpCase(
        RestMirror("GET", f"{_API}/variables/{{variable_key}}", "none"), _setup_key, True
    ),
    "secrets/variables/create_requested": OpCase(
        RestMirror("POST", f"{_API}/variables", "body"), _setup_create, False
    ),
    "secrets/variables/remove_requested": OpCase(
        RestMirror("DELETE", f"{_API}/variables/{{variable_key}}", "none"), _setup_key, False
    ),
    "secrets/variables/versions_requested": OpCase(
        RestMirror("GET", f"{_API}/variables/{{variable_key}}/versions", "query"), _setup_versions, True
    ),
    "secrets/variables/resolve_requested": OpCase(
        RestMirror("POST", f"{_API}/variables/resolve", "body"), _setup_resolve, True
    ),
}


_normalize = CommandResult(_VOLATILE_KEYS, _TRANSPORT_MARKER, "_X_").normalize


def _items_by_key(payload: JsonObject) -> dict[str, JsonObject]:
    items = payload.get("items")
    if not isinstance(items, list):
        raise AssertionError("resolve payload must have items[]")
    rows: dict[str, JsonObject] = {}
    for item in items:
        row = require_json_object(item, "resolve.item")
        key = row.get("variable_key")
        if not isinstance(key, str) or key == "":
            raise AssertionError(f"resolve item variable_key required, got {row!r}")
        rows[key] = row
    return rows


def _assert_shared_variable_keys(ws_result: JsonObject, rest_result: JsonObject) -> None:
    """Каталог компании пишут параллельные тесты: сравниваются ключи, видимые обоим вызовам."""
    ws_rows = _items_by_key(ws_result)
    rest_rows = _items_by_key(rest_result)
    shared = sorted(set(ws_rows) & set(rest_rows))
    if "company_name" not in shared:
        raise AssertionError("resolve must include seeded company_name in both WS and REST")
    for key in shared:
        assert _normalize(ws_rows[key]) == _normalize(rest_rows[key]), (
            f"WS != REST resolve variable_key={key}"
        )


async def _rest_command(
    *, client: AsyncClient, headers: dict[str, str], rest: RestMirror[PayloadStrategy], payload: JsonObject
) -> JsonObject:
    path_params = {key: str(payload[key]) for key in _PATH_PLACEHOLDER.findall(rest.url)}
    url = rest.url.format(**path_params)
    json_body: JsonObject | None = None
    query = None
    if rest.strategy == "body":
        json_body = payload
    elif rest.strategy == "body_minus_path":
        json_body = {k: v for k, v in payload.items() if k not in path_params}
    elif rest.strategy == "query":
        query = query_params(payload, path_params)
    response = await client.request(rest.method, url, headers=headers, json=json_body, params=query)
    return expect_json(response, ok=(200, 201, 202), label=f"REST {rest.method} {url}")


def test_every_secrets_operation_has_live_case() -> None:
    missing = sorted(set(SECRETS_OPERATIONS) - set(_CASES))
    extra = sorted(set(_CASES) - set(SECRETS_OPERATIONS))
    assert not missing, f"нет live-кейса для {missing}"
    assert not extra, f"лишние live-кейсы {extra}"


@pytest.mark.asyncio
@pytest.mark.timeout(60)
@pytest.mark.parametrize("canonical_type", sorted(_CASES))
async def test_secrets_op_ws_rest_identical(
    canonical_type: str,
    secrets_service: None,
    realtime_service: None,
    secrets_client_http: AsyncClient,
    system_commands: CommandSession,
    unique_id: str,
) -> None:
    _ = secrets_service, realtime_service
    case = _CASES[canonical_type]
    ws_ctx = LiveCtx(client=secrets_client_http, headers=system_commands.principal.headers, unique_id=unique_id, suffix="ws")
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
        rest_ctx = LiveCtx(client=secrets_client_http, headers=system_commands.principal.headers, unique_id=unique_id, suffix="rest")
        rest_payload = await case.setup(rest_ctx)
        rest_marker = rest_ctx.marker
    rest_result = await _rest_command(
        client=secrets_client_http, headers=system_commands.principal.headers, rest=case.rest, payload=rest_payload
    )
    if case.compare == "marker_row":
        if rest_marker is None:
            raise AssertionError("marker_row compare requires marker")
        assert _normalize(row_by_marker(ws_result, "variable_key", rest_marker)) == _normalize(
            row_by_marker(rest_result, "variable_key", rest_marker)
        ), f"WS != REST row для {canonical_type}"
        return
    if canonical_type == "secrets/variables/resolve_requested":
        _assert_shared_variable_keys(ws_result, rest_result)
        return
    assert _normalize(ws_result) == _normalize(rest_result), (
        f"WS != REST для {canonical_type}\nWS: {ws_result}\nREST: {rest_result}"
    )
