"""Synthetic upstream wire formats, served over real HTTP in Router tests."""

import asyncio
import json
from collections.abc import AsyncIterator

import httpx2
from aiohttp import web
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from core.types import JsonObject, parse_json_object
from tests.router.load_probe import probe_prompt

DETAILS: JsonObject = {
    "reasoning_details": [
        {"type": "reasoning.summary", "summary": "summary", "index": 0},
        {"type": "reasoning.encrypted", "data": "opaque-1", "index": 1},
    ]
}
CHAT_USAGE: JsonObject = {
    "prompt_tokens": 40,
    "completion_tokens": 15,
    "total_tokens": 55,
    "prompt_tokens_details": {"cached_tokens": 32},
    "completion_tokens_details": {"reasoning_tokens": 9},
}


def _sse(events: list[JsonObject], *, named: bool, done: bool = False) -> StreamingResponse:
    frames = [b": keep-alive\r\n\r\n"]
    for item in events:
        name = f"event: {item['type']}\r\n" if named else ""
        raw = json.dumps(item, ensure_ascii=False)
        frames.append(f"{name}data: {raw}\r\n\r\n".encode())
    if done:
        frames.append(b"data: [DONE]\n\n")
    return StreamingResponse(iter(frames), media_type="text/event-stream")


def response_events(body: JsonObject) -> Response:
    assert body["model"] == "upstream" and body["store"] is False
    assert body["max_output_tokens"] == 100 and "stream_options" not in body
    case = body["input"]
    details: JsonObject = {"cached_tokens": 32}
    if case == "cache-ttl":
        details.update({
            "cache_write_tokens": 5,
            "cache_write_tokens_details": {"ttl_30m_tokens": 3, "ttl_12h_tokens": 2},
        })
    status = "incomplete" if case == "limit" else "completed"
    response: JsonObject = {
        "id": "resp_1", "object": "response", "model": "upstream",
        "created_at": 123, "status": status, "error": None,
        "output": [
            {"id": "rs_0", "type": "reasoning", "encrypted_content": "opaque-1",
             "summary": [{"type": "summary_text", "text": "summary"}]},
            {"id": "msg_1", "type": "message", "role": "assistant", "status": status,
             "content": [{"type": "output_text", "text": "ответ", "annotations": []}]},
        ],
        "usage": {"input_tokens": 40, "output_tokens": 15, "total_tokens": 55,
                  "input_tokens_details": details, "output_tokens_details": {"reasoning_tokens": 9}},
    }
    if status == "incomplete":
        response["incomplete_details"] = {"reason": "max_output_tokens"}
    if not body.get("stream"):
        return JSONResponse(response)
    events: list[JsonObject] = [
        {"type": "response.created", "sequence_number": 0,
         "response": {**response, "status": "in_progress", "output": [], "usage": None}},
        {"type": "response.reasoning_summary_text.delta", "sequence_number": 1,
         "item_id": "rs_0", "output_index": 0, "summary_index": 0, "delta": "summary"},
        {"type": "response.output_text.delta", "sequence_number": 2,
         "item_id": "msg_1", "output_index": 1, "content_index": 0, "delta": "ответ"},
        {"type": f"response.{status}", "sequence_number": 3, "response": response},
    ]
    if case == "gap":
        del events[1]
    elif case == "duplicate":
        events.insert(2, events[1])
    elif case == "changed-id":
        response["id"] = "resp_2"
    elif case == "cut":
        _ = events.pop()
    elif case == "failed":
        events[-1] = {"type": "response.failed", "sequence_number": 3,
                      "response": {**response, "status": "failed", "error": {"message": "private"}}}
    return _sse(events, named=True)


def chat_events(body: JsonObject) -> Response:
    case = body["fixture_case"]
    details: JsonObject = {}
    if case == "openrouter":
        details = DETAILS
    elif case == "deepseek":
        details = {"reasoning_content": "fixture"}
    elif case == "parsed":
        details = {"reasoning": "fixture"}
    elif case == "refusal":
        details = {"refusal": "not available"}
    elif case in ("tools", "portable"):
        signature: JsonObject = {} if case == "portable" else {"extra_content": {"google": {"thought_signature": "opaque-2"}}}
        deltas: list[JsonObject] = [
            {"tool_calls": [{"index": 0, "id": "c0", "type": "function", **signature,
                             "function": {"name": "lookup", "arguments": "{"}},
                            {"index": 1, "id": "c1", "type": "function",
                             "function": {"name": "lookup", "arguments": "{"}}]},
            {"tool_calls": [{"index": 1, "function": {"arguments": '"x":2}'}},
                            {"index": 0, "function": {"arguments": '"x":1}'}}]},
        ]
        frames: list[JsonObject] = [
            {"id": "r", "choices": [{"index": 0, "delta": delta, "finish_reason": None}]} for delta in deltas
        ]
        frames.extend([{"id": "r", "choices": [{"index": 0, "delta": {}, "finish_reason": "tool_calls"}]},
                       {"id": "r", "choices": [], "usage": CHAT_USAGE}])
        return _sse(frames, named=False, done=True)
    elif case == "followup":
        messages = body["messages"]
        assert isinstance(messages, list) and isinstance(messages[1], dict)
        calls = messages[1]["tool_calls"]
        assert isinstance(calls, list) and isinstance(calls[0], dict)
        assert calls[0]["extra_content"] == {"google": {"thought_signature": "opaque-2"}}
        assert messages[1]["reasoning_details"] == DETAILS["reasoning_details"]
    message: JsonObject = {"role": "assistant", "content": None if case == "refusal" else "answer", **details}
    if body.get("stream"):
        frames = [
            {"id": "r", "choices": [{"index": 0, "delta": message, "finish_reason": None}]},
            {"id": "r", "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]},
            {"id": "r", "choices": [], "usage": CHAT_USAGE},
        ]
        if case == "duplicate-usage":
            frames.append(frames[-1])
        elif case == "late-delta":
            frames.append(frames[0])
        return _sse(frames, named=False, done=True)
    return JSONResponse({"id": "r", "model": "upstream", "created": 123, "object": "chat.completion",
                         "choices": [{"index": 0, "message": message, "finish_reason": "stop"}], "usage": CHAT_USAGE})


def claude_events(body: JsonObject) -> Response:
    assert body["model"] == "upstream"
    assert body["max_tokens"] == 200 and "stream_options" not in body
    usage: JsonObject = {
        "input_tokens": 5, "cache_read_input_tokens": 31, "cache_creation_input_tokens": 4,
        "cache_creation": {"ephemeral_5m_input_tokens": 3, "ephemeral_1h_input_tokens": 1},
        "output_tokens": 15,
    }
    thinking: JsonObject = {"type": "thinking", "thinking": "fixture", "signature": "opaque-sig"}
    hidden: JsonObject = {"type": "redacted_thinking", "data": "opaque-data"}
    message: JsonObject = {
        "id": "msg_0", "type": "message", "model": "upstream", "role": "assistant",
        "content": [thinking, hidden, {"type": "text", "text": "ok"}],
        "usage": usage, "stop_reason": "end_turn", "stop_sequence": None,
    }
    case = body.get("system")
    if case == "overloaded":
        return Response(status_code=529)
    if case == "followup":
        history = body["messages"]
        assert isinstance(history, list) and isinstance(history[1], dict)
        assert history[1]["content"] == message["content"]
    if not body.get("stream"):
        return JSONResponse(message)
    events: list[JsonObject] = [
        {"type": "message_start", "message": {**message, "usage": {**usage, "output_tokens": 1},
                                               "stop_reason": None, "content": []}},
        {"type": "ping"},
        {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": ""}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "thinking_delta", "thinking": "fixture"}},
        {"type": "content_block_delta", "index": 0, "delta": {"type": "signature_delta", "signature": "opaque-sig"}},
        {"type": "content_block_stop", "index": 0},
        {"type": "content_block_start", "index": 1, "content_block": hidden},
        {"type": "content_block_stop", "index": 1},
        {"type": "content_block_start", "index": 2, "content_block": {"type": "tool_use", "id": "t1", "name": "lookup", "input": {}}},
        {"type": "content_block_delta", "index": 2, "delta": {"type": "input_json_delta", "partial_json": '{"q":'}},
        {"type": "content_block_delta", "index": 2, "delta": {"type": "input_json_delta", "partial_json": '1}'}},
        {"type": "content_block_stop", "index": 2},
        {"type": "message_delta", "delta": {"stop_reason": None}, "usage": {"output_tokens": 9}},
        {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 15}},
        {"type": "message_stop"},
    ]
    if case == "unfinished":
        del events[11]
    elif case == "mismatch":
        events[4]["index"] = 1
    elif case == "rollback":
        events[-2]["usage"] = {"output_tokens": 8}
    elif case == "error":
        events[4] = {"type": "error", "error": {"type": "overloaded_error", "message": "private"}}
    return _sse(events, named=True)


def gemini_events(body: JsonObject, *, stream: bool) -> Response:
    assert "model" not in body and "stream" not in body
    assert body["generationConfig"] == {"maxOutputTokens": 100}
    case = body.get("fixture_case")
    parts: list[JsonObject] = [
        {"thought": True, "text": "summary"},
        {"functionCall": {"name": "read", "args": {}}, "thoughtSignature": "opaque-sig"},
    ]
    if case == "followup":
        contents = body["contents"]
        assert isinstance(contents, list) and contents[1] == {"role": "model", "parts": parts}
    usage: JsonObject = {
        "promptTokenCount": 40, "cachedContentTokenCount": 32, "candidatesTokenCount": 6,
        "thoughtsTokenCount": 9, "totalTokenCount": 55,
    }
    if case == "tools":
        usage["toolUsePromptTokenCount"] = 3
    if case == "bad-total":
        usage["totalTokenCount"] = 46
    shot: JsonObject = {"responseId": "g1", "modelVersion": "upstream"}
    candidate: JsonObject = {"index": 0, "content": {"role": "model", "parts": parts}}
    final: JsonObject = {
        **shot, "candidates": [{**candidate, "finishReason": "STOP"}], "usageMetadata": usage,
    }
    if case == "safety":
        final = {**shot, "promptFeedback": {"blockReason": "SAFETY"}}
    if not stream:
        return JSONResponse(final)
    first: JsonObject = {**shot, "candidates": [candidate]}
    if case == "mismatch":
        final["responseId"] = "g2"
    if case == "error":
        final = {"error": {"message": "private upstream error"}}
    elif case != "safety":
        final["candidates"] = [{"index": 0, "finishReason": "STOP"}]
    return _sse([first] if case == "partial" else [first, final], named=False)


def install_messages_provider(app: FastAPI, sends: list[str]) -> None:
    @app.post("/v1/messages")
    async def messages(request: Request) -> Response:
        sends.append(request.headers["x-api-key"])
        assert "authorization" not in request.headers and "x-linnex-service" not in request.headers
        assert request.headers["anthropic-version"] in ("2023-06-01", "2026-10-21")
        return claude_events(parse_json_object(await request.body(), "messages"))


def install_chat_provider(app: FastAPI, sends: list[str]) -> None:
    @app.post("/v1/chat/completions")
    async def chat(request: Request) -> Response:
        assert "idempotency-key" not in request.headers
        assert "x-linnex-service" not in request.headers
        sends.append(request.headers["authorization"])
        body = parse_json_object(await request.body(), "provider")
        assert body["model"] == "upstream" and "fallback_models" not in body
        if request.headers["authorization"] == "Bearer limited-pool-key":
            return JSONResponse({"error": {"message": "limited"}}, status_code=429, headers={"retry-after": "1"})
        if request.headers["authorization"] == "Bearer veto-pool-key":
            return Response(status_code=429, headers={"x-should-retry": "false", "retry-after": "1"})
        if request.headers["authorization"] == "Bearer uncertain-pool-key":
            return Response(status_code=500)
        if isinstance(body.get("fixture_status"), int):
            status = body["fixture_status"]
            assert isinstance(status, int)
            headers = {"x-should-retry": "false"} if body.get("fixture_code") == "veto" else {}
            if isinstance(delay := body.get("fixture_delay"), str):
                headers["retry-after"] = delay
            return JSONResponse({"error": {"message": "private-provider-detail", "code": body.get("fixture_code")}},
                                status_code=status,
                                headers=headers)
        if body.get("fixture_case"):
            return chat_events(body)
        if body["messages"] == [{"role": "user", "content": "portable"}]:
            assert body["stream"] is True and body["parallel_tool_calls"] is True and body["tool_choice"] == "required"
            assert body["tools"] == [{"type": "function", "function": {"name": "lookup", "parameters": {"type": "object"}}}]
            return chat_events({"fixture_case": "portable"})
        if body["messages"] == [{"role": "user", "content": "timeout"}]:
            return Response(status_code=408)
        if body["messages"] == [{"role": "user", "content": "partial-tool"}]:
            chunk = b'data: {"id":"r","choices":[{"index":0,"delta":{"tool_calls":[{"index":0,"function":{"arguments":"{"}}]},"finish_reason":null}]}\n\n'
            return StreamingResponse(iter([chunk]), media_type="text/event-stream")
        usage: JsonObject = {
            "prompt_tokens": 100,
            "completion_tokens": 5,
            "total_tokens": 105,
            "cost": 0.000001,
            "prompt_tokens_details": {"cached_tokens": 80, "cache_write_tokens": 5},
        }
        if request.headers["authorization"] == "Bearer free-key":
            usage["cost"] = 0.0
        elif body["messages"] == [{"role": "user", "content": "token-price"}]:
            _ = usage.pop("cost")
        if body["messages"] == [{"role": "user", "content": "mixed-ttl"}]:
            _ = usage.pop("cost")
            usage["prompt_tokens_details"] = {
                "cached_tokens": 80, "cache_write_tokens": 5, "cache_write_5m_tokens": 3, "cache_write_1h_tokens": 2,
            }
        if body["messages"] == [{"role": "user", "content": "partial-usage"}]:
            usage = {"prompt_tokens": 100}
        if body.get("stream"):
            assert body["stream_options"] == {"include_usage": True}
            if body["messages"] == [{"role": "user", "content": "cancel"}]:

                async def unfinished() -> AsyncIterator[bytes]:
                    yield b'data: {"id":"partial","choices":[{"index":0,"delta":{"content":"partial"},"finish_reason":null}]}\n\n'
                    await asyncio.sleep(10)

                return StreamingResponse(unfinished(), media_type="text/event-stream")
            content = "ok"
            output = body.get("response_format")
            if isinstance(output, dict) and isinstance(schema := output.get("json_schema"), dict):
                if schema.get("name") == "ToolTagGroupDescribeResult":
                    assert output["type"] == "json_schema" and schema["strict"] is True
                    assert "calculator: Math expressions" in str(body["messages"])
                    assert "flow_ids" not in str(body["messages"])
                    content = json.dumps({"description_ru": "Формулы", "description_en": "Formulas"})
                if schema.get("name") == "ReflectionCritiqueResult":
                    assert output["type"] == "json_schema" and schema["strict"] is True
                    content = json.dumps({"decision": "approved", "summary": "checked", "confidence": 1, "issues": []})
            chunk = {"id": "r", "object": "chat.completion.chunk", "model": "upstream",
                     "choices": [{"index": 0, "delta": {"content": content}, "finish_reason": None}]}
            return StreamingResponse(
                iter(
                    [
                        b"data: " + json.dumps(chunk).encode() + b"\r\n\r\n",
                        b'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\n',
                        b"data: " + json.dumps({"choices": [], "usage": usage}).encode() + b"\n\n",
                        b"data: [DONE]\n\n",
                    ]
                ),
                # An external provider may report these names. They never describe our local device.
                headers={"server-timing": "queue;dur=123, compute;dur=456"},
                media_type="text/event-stream",
            )
        # A tenant's synthetic upstream key must match the request under concurrent load.
        credential = request.headers["authorization"]
        marker = "Bearer tenant-key-"
        expected = probe_prompt(int(credential.removeprefix(marker)) if credential.startswith(marker) else None)
        return JSONResponse(
            {
                "id": "r",
                "object": "chat.completion",
                "model": "upstream",
                "created": 123,
                "choices": [
                    {
                        "index": 0,
                        "message": {
                            "role": "assistant",
                            "content": expected if body["messages"] == [
                                {"role": "user", "content": expected}
                            ] else "ok",
                        },
                        "finish_reason": "stop",
                    }
                ],
                "usage": usage,
            }
        )


def install_paused_stream(
    app: web.Application, upstream: httpx2.AsyncClient, origin: str, release: asyncio.Event,
) -> None:
    """Pause only after the actual upstream sent a first frame, before the final accounting frame."""
    async def stream_reply(request: web.Request) -> web.StreamResponse:
        assert "x-linnex-service" not in request.headers
        reply = await upstream.post(
            origin + request.path, content=await request.read(),
            headers={"authorization": request.headers["authorization"], "content-type": "application/json"},
        )
        first, separator, rest = reply.content.partition(b"\r\n\r\n")
        assert separator and b"[DONE]" in rest
        stream = web.StreamResponse(headers={"content-type": "text/event-stream"})
        _ = await stream.prepare(request)
        await stream.write(first + separator)
        _ = await release.wait()
        # SIGKILL tests intentionally drop the downstream after the first event.
        if request.transport is not None and not request.transport.is_closing():
            await stream.write(rest)
        return stream

    _ = app.router.add_post("/v1/chat/completions", stream_reply)
