"""OpenAI chat completions on the worker's HTTP server, with per-test routes and history."""

import asyncio
import json
from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from typing import Literal

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from core.types import JsonObject, parse_json_object
from tests.fixtures.emulators import EmulatorServer

type Reply = Callable[[], Response]


@dataclass(frozen=True, slots=True)
class ChatRequest:
    model: str
    headers: dict[str, str]
    body: JsonObject


@dataclass(frozen=True, slots=True)
class OpenAIEmulator:
    base_url: str
    models: dict[str, Reply] = field(default_factory=dict)
    requests: list[ChatRequest] = field(default_factory=list)

    async def chat(self, request: Request) -> Response:
        body = parse_json_object(await request.body())
        model = str(body.get("model") or "")
        self.requests.append(ChatRequest(model, dict(request.headers), body))
        respond = self.models.get(model)
        if respond is None:
            return JSONResponse({"error": f"unexpected model {model}"}, status_code=404)
        return respond()


@pytest.fixture
def openai_api(emulator_server: EmulatorServer) -> Iterator[OpenAIEmulator]:
    app = FastAPI()
    with emulator_server.serve(app) as url:
        api = OpenAIEmulator(f"{url}/v1")
        app.add_api_route("/v1/chat/completions", api.chat, methods=["POST"])
        yield api


def json_reply(status: int, payload: JsonObject) -> Reply:
    return lambda: JSONResponse(payload, status_code=status)


def rate_limited(seconds: int, *, http_date: bool = False) -> Reply:
    def respond() -> Response:
        retry = str(seconds)
        if http_date:
            retry = format_datetime(datetime.now(UTC) + timedelta(seconds=seconds), usegmt=True)
        return JSONResponse(
            {"error": "rate_limited"}, status_code=429, headers={"Retry-After": retry}
        )

    return respond


def sse_text(
    text: str | None,
    *,
    delay_before_first_chunk: float = 0,
    end: Literal["done", "invalid", "eof"] = "done",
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
        if text is not None:
            yield event({"content": text}, None)
        if end == "invalid":
            yield "data: {not-json}\n\n"
        elif end == "done":
            yield event({}, "stop")
            yield "data: [DONE]\n\n"

    return lambda: StreamingResponse(stream(), media_type="text/event-stream")
