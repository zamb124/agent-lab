"""OpenAI chat completions on the worker's HTTP server, with per-test routes and history."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from typing import Literal
from uuid import uuid4

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from linnex_native import turn_body_digest

from core.ai.router_flow import (
    ProxyScope,
    ProxyTurn,
    SignedRoute,
    authenticate_turn,
)
from core.types import JsonObject, parse_json_object
from tests.fixtures.emulators import EmulatorServer

type Reply = Callable[[], Response]


@dataclass(frozen=True, slots=True)
class ChatRequest:
    model: str
    headers: dict[str, str]
    body: JsonObject
    route: SignedRoute


@dataclass(frozen=True, slots=True)
class OpenAIEmulator:
    base_url: str
    models: dict[str, Reply] = field(default_factory=dict)
    requests: list[ChatRequest] = field(default_factory=list)

    def turn(self) -> ProxyTurn:
        turn = ProxyTurn.for_request(
            company_id="test-company", user_id="test-user", request_id=str(uuid4()),
            scope=ProxyScope(kind="execution", namespace="test", resource_id="test-resource"),
        )
        return replace(turn, url=self.base_url)

    async def chat(self, request: Request) -> Response:
        raw = await request.body()
        body = parse_json_object(raw)
        model = str(body.get("model") or "")
        token = request.headers["authorization"].removeprefix("Bearer ")
        route = authenticate_turn(token, turn_body_digest(raw)).route
        assert route.model == model and route.method == "chat/completions"
        self.requests.append(ChatRequest(model, dict(request.headers), body, route))
        respond = self.models.get(model)
        if respond is None:
            return JSONResponse({"error": f"unexpected model {model}"}, status_code=404)
        response = respond()
        _ = response.headers.setdefault("x-request-id", str(uuid4()))
        return response


@pytest.fixture
def openai_api(emulator_server: EmulatorServer) -> Iterator[OpenAIEmulator]:
    app = FastAPI()
    with emulator_server.serve(app) as url:
        api = OpenAIEmulator(f"{url}/v1")
        app.add_api_route("/v1/chat/completions", api.chat, methods=["POST"])
        yield api


def json_reply(status: int, payload: JsonObject) -> Reply:
    return lambda: JSONResponse(payload, status_code=status)


def router_refusal(status: int, *, retry_after: str | None = None) -> Response:
    request_id = str(uuid4())
    code = {
        429: "provider_rate_limited", 404: "provider_model_not_found",
        400: "provider_context_length", 422: "provider_context_length",
    }[status]
    headers = {"x-request-id": request_id, "x-linnex-model-refused": "true"}
    if retry_after:
        headers["retry-after"] = retry_after
    return JSONResponse({"request_id": request_id, "error": {"code": code}}, status_code=status, headers=headers)


def rate_limited(seconds: int, *, http_date: bool = False) -> Reply:
    def respond() -> Response:
        retry = str(seconds)
        if http_date:
            retry = format_datetime(datetime.now(UTC) + timedelta(seconds=seconds), usegmt=True)
        return router_refusal(429, retry_after=retry)

    return respond


def sse_text(
    text: str | None,
    *,
    preceding_deltas: tuple[JsonObject, ...] = (),
    delay_before_first_chunk: float = 0,
    delay_after_deltas: float = 0,
    end: Literal["done", "invalid", "eof"] = "done",
    finish_reason: str | None = "stop",
) -> Reply:
    def event(delta: JsonObject, reason: str | None) -> str:
        chunk: JsonObject = {
            "id": "chatcmpl-test",
            "object": "chat.completion.chunk",
            "choices": [{"index": 0, "delta": delta, "finish_reason": reason}],
        }
        if reason:
            chunk["usage"] = {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}
        return f"data: {json.dumps(chunk)}\n\n"

    async def stream() -> AsyncIterator[str]:
        if delay_before_first_chunk:
            await asyncio.sleep(delay_before_first_chunk)
        for delta in preceding_deltas:
            yield event(delta, None)
        if delay_after_deltas:
            await asyncio.sleep(delay_after_deltas)
        if text is not None:
            yield event({"content": text}, None)
        if end == "invalid":
            yield "data: {not-json}\n\n"
        elif end == "done":
            if finish_reason is not None:
                yield event({}, finish_reason)
            yield "data: [DONE]\n\n"

    return lambda: StreamingResponse(stream(), media_type="text/event-stream")
