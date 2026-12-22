"""E2E OpenAI LLM proxy через flows HTTP (editor JWT OnlyOffice)."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence

import pytest
from httpx2 import AsyncClient

from core.ai.providers import LINNEX_LLM_AUTO_MODEL
from core.types import JsonObject, parse_json_object, require_json_array, require_json_object
from tests.flows.llm_proxy._helpers import (
    LLM_CHAT_COMPLETIONS_PATH,
    LLM_MODELS_PATH,
)
from tests.flows.llm_proxy.contract.conftest import office_editor_bearer

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("seed_public_flows")]


async def test_e2e_llm_proxy_models_list_auto(
    flows_client_http: AsyncClient,
    auth_token: str,
    flows_service: None,
) -> None:
    _ = flows_service
    bearer = office_editor_bearer(auth_token=auth_token)
    response = await flows_client_http.get(
        LLM_MODELS_PATH,
        headers={"Authorization": f"Bearer {bearer}"},
    )
    assert response.status_code == 200
    body = parse_json_object(response.content)
    assert body["object"] == "list"
    model_ids = [require_json_object(item)["id"] for item in require_json_array(body["data"])]
    assert LINNEX_LLM_AUTO_MODEL in model_ids
    assert all(isinstance(model_id, str) and model_id for model_id in model_ids)


@pytest.mark.real_taskiq
async def test_e2e_llm_proxy_chat_completions(
    flows_client_http: AsyncClient,
    auth_token: str,
    mock_llm_redis: Callable[[Sequence[object]], Awaitable[None]],
    flows_service: None,
) -> None:
    _ = flows_service
    await mock_llm_redis([{"type": "text", "content": "Hello from MockLLM"}])
    bearer = office_editor_bearer(auth_token=auth_token)
    response = await flows_client_http.post(
        LLM_CHAT_COMPLETIONS_PATH,
        headers={"Authorization": f"Bearer {bearer}"},
        json={
            "model": "auto",
            "messages": [{"role": "user", "content": "Hello from agent llm proxy"}],
            "stream": False,
        },
    )
    assert response.status_code == 200
    body = parse_json_object(response.content)
    assert body["object"] == "chat.completion"
    choice, = require_json_array(body["choices"])
    message = require_json_object(require_json_object(choice)["message"])
    assert isinstance(message["content"], str)
    assert message["content"].strip()
    # The text-only mock supplies no metering. Zero tokens and free usage would be fabricated.
    assert "usage" not in body


@pytest.mark.real_taskiq
async def test_e2e_llm_proxy_chat_completions_stream(
    flows_client_http: AsyncClient,
    auth_token: str,
    mock_llm_redis: Callable[[Sequence[object]], Awaitable[None]],
    mock_llm_capture: Callable[[], Awaitable[list[JsonObject]]],
    flows_service: None,
) -> None:
    _ = flows_service
    await mock_llm_redis([{"type": "text", "content": "Streamed hello"}])
    bearer = office_editor_bearer(auth_token=auth_token)
    response = await flows_client_http.post(
        LLM_CHAT_COMPLETIONS_PATH,
        headers={"Authorization": f"Bearer {bearer}"},
        json={
            "model": "auto",
            "messages": [{"role": "user", "content": "Hello from agent llm stream"}],
            "stream": True,
        },
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    text = response.text
    streamed_content = ""
    for line in text.splitlines():
        if not line.startswith("data: ") or line == "data: [DONE]":
            continue
        chunk = parse_json_object(line.removeprefix("data: "))
        choices_raw = chunk.get("choices")
        if not isinstance(choices_raw, list):
            continue
        for choice_item in choices_raw:
            if not isinstance(choice_item, dict):
                continue
            choice = require_json_object(choice_item, "llm_proxy.sse.choice")
            delta_raw = choice.get("delta")
            if not isinstance(delta_raw, dict):
                continue
            delta: JsonObject = require_json_object(delta_raw, "llm_proxy.sse.delta")
            content = delta.get("content")
            if isinstance(content, str):
                streamed_content += content
    [call] = await mock_llm_capture()
    assert "llm_context" not in call
    assert streamed_content == "Streamed hello"
    assert '"usage"' not in text
    assert text.rstrip().endswith("data: [DONE]")


async def test_e2e_llm_proxy_requires_bearer(
    flows_client_http: AsyncClient,
    flows_service: None,
) -> None:
    _ = flows_service
    response = await flows_client_http.get(LLM_MODELS_PATH)
    assert response.status_code == 401


@pytest.mark.real_taskiq
@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize("empty", [False, True])
async def test_proxy_result_contract(
    flows_client_http: AsyncClient, auth_token: str, flows_service: None,
    mock_llm_redis: Callable[[Sequence[object]], Awaitable[None]], stream: bool, empty: bool,
) -> None:
    _ = flows_service
    calls = [{"id": key, "tool": "lookup", "args": {"key": key}} for key in ("first", "second")]
    await mock_llm_redis([{"type": "text", "content": ""} if empty else {"type": "tool_calls", "calls": calls}])
    bearer = office_editor_bearer(auth_token=auth_token)
    response = await flows_client_http.post(
        LLM_CHAT_COMPLETIONS_PATH, headers={"Authorization": f"Bearer {bearer}"},
        json={
            "model": "auto", "stream": stream, "messages": [{"role": "user", "content": "Lookup both"}],
            "tools": [{"type": "function", "function": {"name": "lookup", "parameters": {"type": "object"}}}],
        },
    )
    if stream:
        assert response.status_code == 200
        events = [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]
        if empty:
            assert len(events) == 2
            payload = parse_json_object(events[-1])
        else:
            assert events[-1] == "[DONE]"
            assert parse_json_object(events[-2])["choices"] == []
            usage = require_json_object(parse_json_object(events[-2])["usage"])
            assert usage == {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
            finish, = require_json_array(parse_json_object(events[-3])["choices"])
            assert require_json_object(finish)["finish_reason"] == "tool_calls"
            payload = parse_json_object(events[-4])
    else:
        assert response.status_code == (502 if empty else 200)
        payload = parse_json_object(response.content)
    if empty:
        if stream:
            assert set(payload) == {"error"}
        else:
            assert payload["service"] == "flows"
            assert payload["request_id"] and payload["trace_id"]
            assert "choices" not in payload and "usage" not in payload
        error = require_json_object(payload["error"])
        assert error["code"] == "llm_proxy_empty_response" and error["type"] == "api_error"
        assert isinstance(error["message"], str) and error["message"]
        return
    choice, = require_json_array(payload["choices"])
    part = require_json_object(choice)
    if not stream:
        assert part["finish_reason"] == "tool_calls"
    result = require_json_object(part["delta" if stream else "message"])
    tools = require_json_array(result["tool_calls"])
    assert len(tools) == 2
    for i, key in enumerate(("first", "second")):
        tool = require_json_object(tools[i])
        assert set(tool) == ({"index", "id", "type", "function"} if stream else {"id", "type", "function"})
        if stream:
            assert tool["index"] == i
        assert tool["id"] == key and tool["type"] == "function"
        function = require_json_object(tool["function"])
        arguments = function["arguments"]
        assert function["name"] == "lookup" and isinstance(arguments, str)
        assert parse_json_object(arguments) == {"key": key}
