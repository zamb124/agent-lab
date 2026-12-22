"""Shared checks for REST and Centrifugo command results."""

from __future__ import annotations

import asyncio
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass, field
from typing import Literal
from uuid import uuid4

from httpx2 import AsyncClient, Response

from core.types import JsonObject, JsonValue, parse_json_object, require_json_object
from tests.fixtures.auth import Principal
from tests.fixtures.clients import ServiceClients
from tests.fixtures.test_database_env import TEST_NETWORKLE_PORT
from tests.realtime.centrifugo_ws import (
    CentrifugoWsClient,
    connect_centrifugo,
    rpc_platform_event,
    wait_platform_event,
)


@dataclass(slots=True)
class _Channel:
    lifetime: AsyncExitStack
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    socket: CentrifugoWsClient | None = None


@dataclass(frozen=True, slots=True)
class CommandSession:
    """Bind one identity to a transport. Private actors use short-lived connections."""

    principal: Principal
    clients: ServiceClients
    _channel: _Channel | None = field(default=None, repr=False)

    @classmethod
    @asynccontextmanager
    async def shared(cls, principal: Principal, clients: ServiceClients) -> AsyncIterator[CommandSession]:
        async with AsyncExitStack() as lifetime:
            yield cls(principal, clients, _Channel(lifetime))

    @asynccontextmanager
    async def _socket(self) -> AsyncIterator[CentrifugoWsClient]:
        channel = self._channel
        if channel is None:
            async with connect_centrifugo(self.principal.token) as ws:
                yield ws
            return
        # One consumer per subscription. Reconnect only between commands, never replay a write.
        async with channel.lock:
            if channel.socket is None or not channel.socket.connected:
                await channel.lifetime.aclose()
                channel.socket = await channel.lifetime.enter_async_context(connect_centrifugo(self.principal.token))
            channel.socket.discard_publications()
            yield channel.socket

    async def send(
        self, *, canonical_type: str, payload: JsonObject, timeout_sec: float = 20.0,
    ) -> JsonObject:
        async with (
            self._socket() as ws,
            self.clients.open("realtime", self.principal.headers) as realtime_session_client,
        ):
            event_id = uuid4().hex
            operation = canonical_type.removesuffix("_requested")
            accepted = await rpc_platform_event(
                ws,
                event_type=canonical_type,
                payload=payload,
                company_id=ws.company_id,
                event_id=event_id,
            )
            assert accepted.get("accepted") is True
            assert accepted.get("event_id") == event_id
            event = await wait_platform_event(
                ws,
                type_=(f"{operation}_succeeded", f"{operation}_failed"),
                meta_where={"causation_id": event_id},
                timeout=timeout_sec,
            )
            url = f"/realtime/api/v1/events/{event_id}"
            stored_http, terminal_http = await asyncio.gather(
                realtime_session_client.get(url), realtime_session_client.get(f"{url}/terminal")
            )
            stored = expect_json(stored_http, ok=(200,), label="stored")
            terminal = expect_json(terminal_http, ok=(200,), label="terminal")
            assert stored["type"] == canonical_type
            assert terminal["type"] == event["type"]
            assert require_json_object(terminal["meta"], "meta")["causation_id"] == event_id
            return event


def response_json(response: Response, label: str) -> JsonObject:
    return parse_json_object(response.content, label)


def expect_json(response: Response, *, ok: tuple[int, ...], label: str) -> JsonObject:
    assert response.status_code in ok, f"{label} {response.status_code}: {response.text}"
    return {} if response.status_code == 204 else response_json(response, label)


def str_field(payload: JsonObject, key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value:
        raise AssertionError(f"{key} is required, got {value!r}")
    return value


def event_payload(event: JsonObject) -> JsonObject:
    raw = event.get("payload")
    return {} if raw is None else require_json_object(raw, "event.payload")


_EMPTY: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class CommandResult:
    """Ignore only the domain's generated fields and explicit transport markers."""

    volatile_keys: frozenset[str]
    marker: re.Pattern[str] = re.compile(r"-(?:ws|rest)(?=$|\W)")
    replacement: str = ""
    error_scope: re.Pattern[str] | None = None

    def normalize(self, value: JsonValue, volatile: frozenset[str] = _EMPTY) -> JsonValue:
        if isinstance(value, dict):
            result: JsonObject = {}
            for key, item in value.items():
                if key in self.volatile_keys or key in volatile:
                    continue
                normalized = self.normalize(item, volatile)
                if key == "error" and self.error_scope is not None and isinstance(normalized, str):
                    normalized = self.error_scope.sub("", normalized)
                result[key] = normalized
            return result
        if isinstance(value, list):
            return [self.normalize(item, volatile) for item in value]
        if isinstance(value, str):
            return self.marker.sub(self.replacement, value)
        return value


@dataclass(frozen=True)
class RestMirror[Strategy: str]:
    method: str
    url: str
    strategy: Strategy
    query_keys: tuple[str, ...] = ()


def error_code(payload: JsonObject) -> str:
    code = payload.get("error_code")
    if isinstance(code, str) and code:
        return code
    raise AssertionError(f"error_code required, got {payload!r}")


def _marker_value(row: JsonObject, field: str) -> JsonValue | None:
    current: JsonValue | None = row
    for part in field.split("."):
        if not isinstance(current, dict):
            return None
        current = current.get(part)
    return current


def row_by_marker(
    payload: JsonObject,
    field: str,
    marker: str,
    *,
    list_key: str = "items",
) -> JsonObject:
    items = payload.get(list_key)
    if not isinstance(items, list):
        raise AssertionError(f"list payload must have {list_key}[]")
    matched = [
        row
        for item in items
        if isinstance(item, dict)
        and _marker_value(row := require_json_object(item, "list.row"), field) == marker
    ]
    if len(matched) != 1:
        raise AssertionError(f"expected one row {field}={marker!r}, got {len(matched)}")
    return matched[0]


def query_params(
    payload: JsonObject,
    path_params: dict[str, str],
    *,
    only: set[str] | None = None,
) -> dict[str, str | int | float | bool | list[str]]:
    query: dict[str, str | int | float | bool | list[str]] = {}
    for key, value in payload.items():
        if key in path_params or value is None or (only is not None and key not in only):
            continue
        if isinstance(value, (str, int, float, bool)):
            query[key] = value
        elif isinstance(value, list) and all(isinstance(item, str) for item in value):
            query[key] = [item for item in value if isinstance(item, str)]
        else:
            raise AssertionError(f"unsupported query parameter: {key}")
    return query


type CompareMode = Literal["normalized", "error_code", "marker_row", "succeeded_only", "failed_only"]
type PayloadStrategy = Literal["body", "body_minus_path", "query", "none"]
type ExpectMode = Literal["succeeded", "failed"]


@dataclass(frozen=True)
class OpCase[Context]:
    rest: RestMirror[PayloadStrategy]
    setup: Callable[[Context], Awaitable[JsonObject]]
    same_resource: bool
    compare: CompareMode
    expect: ExpectMode
    marker_field: str
    list_key: str


@dataclass(frozen=True)
class OperationFactory[Context]:
    marker_field: str
    failed_compare: CompareMode = "normalized"

    def __call__(
        self,
        method: str,
        url: str,
        strategy: PayloadStrategy,
        setup: Callable[[Context], Awaitable[JsonObject]],
        *,
        same: bool,
        compare: CompareMode | None = None,
        list_key: str = "items",
        expect: ExpectMode = "succeeded",
        marker_field: str | None = None,
        query_keys: tuple[str, ...] = (),
    ) -> OpCase[Context]:
        return OpCase(
            RestMirror(method, url, strategy, query_keys),
            setup,
            same,
            compare or (self.failed_compare if expect == "failed" else "normalized"),
            expect,
            self.marker_field if marker_field is None else marker_field,
            list_key,
        )


async def create_networkle_template(
    client: AsyncClient, headers: dict[str, str], token: str,
) -> JsonObject:
    response = await client.post(
        f"http://localhost:{TEST_NETWORKLE_PORT}/networkle/api/v1/namespaces/templates",
        headers=headers,
        json={"template_id": f"tmpl-{token}", "name": f"Live tmpl {token}"},
    )
    return expect_json(response, ok=(201,), label="create_template")


async def empty_payload(_ctx: object) -> JsonObject:
    return {}
