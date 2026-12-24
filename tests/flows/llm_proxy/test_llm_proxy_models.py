"""Каталог моделей LLM proxy."""

from __future__ import annotations

import httpx2
import pytest
from openai import DefaultHttpx2Client, OpenAI

from apps.flows.di import FlowsDi
from apps.flows.src.llm_proxy.catalog import (
    read_llm_proxy_model_ids,
    resolve_chat_model,
    validate_requested_model,
)
from apps.flows.src.llm_proxy.completion import (
    ProxyCallState,
    call_error,
    finish_sse,
    is_rate_limit_error,
)
from apps.flows.src.llm_proxy.lara_bridge import list_lara_branch_model_ids
from core.ai.models import AIModelRecord, ResolvedAIModel
from core.ai.providers import (
    LINNEX_LLM_FREE_MODEL,
    LINNEX_LLM_PROVIDER,
    AICapability,
)
from core.clients.llm.errors import LLMSelectionUnavailableError
from core.clients.llm.openai_api_codec import build_chat_completion_chunk, sse_data_line
from core.office.ai_settings import PLATFORM_AUTO_MODEL_ID
from core.types import JsonObject, parse_json_object, require_json_array, require_json_object
from core.websocket import WsCommandError


def test_catalog_advertises_only_configured_lara_branches() -> None:
    assert list_lara_branch_model_ids([]) == []
    assert list_lara_branch_model_ids(["help", "help"]) == ["lara:help"]
    assert list_lara_branch_model_ids(["alpha", "documents"]) == ["lara:documents", "lara:alpha"]


def test_validate_requested_agent_model_rejects_unknown_model() -> None:
    allowed = {PLATFORM_AUTO_MODEL_ID, "openrouter:qwen/qwen3-coder:free"}
    with pytest.raises(WsCommandError) as exc_info:
        _ = validate_requested_model("anthropic:claude-3.5-sonnet", allowed)
    assert exc_info.value.code == "ws_invalid_payload"
    assert exc_info.value.error_code == "llm_proxy_model_not_allowed"


def test_validate_requested_agent_model_accepts_auto() -> None:
    allowed = {PLATFORM_AUTO_MODEL_ID}
    assert validate_requested_model("auto", allowed) == PLATFORM_AUTO_MODEL_ID


@pytest.mark.asyncio
async def test_read_llm_proxy_model_ids_uses_catalog_and_llm_models_service(
    di: FlowsDi,
    seed_public_flows: None,
    unique_id: str,
) -> None:
    _ = seed_public_flows
    model_id = f"qwen-{unique_id}:free"
    catalog_record = AIModelRecord(
        provider="openrouter",
        model_id=model_id,
        capabilities=(AICapability.LLM_CHAT,),
        input_modalities=("text",),
        output_modalities=("text",),
    )
    _ = await AIModelRecord.set(catalog_record)

    try:
        service = di.llm_models_service
        model_ids = await read_llm_proxy_model_ids(service)
        _ = await AIModelRecord.objects.filter(ai_model_id=catalog_record.ai_model_id).update(availability_status="disabled")
        assert f"openrouter:{model_id}" not in await read_llm_proxy_model_ids(service)
        assert not await AIModelRecord.catalog_entries_by_id_unordered(set())
    finally:
        stored = await AIModelRecord.by_provider_and_model_id("openrouter", model_id)
        if stored is not None:
            _ = await stored.delete()

    assert len(model_ids) == len(set(model_ids))
    assert model_ids[0] == PLATFORM_AUTO_MODEL_ID
    assert "image-auto" in model_ids
    assert "lara:documents" in model_ids
    assert f"openrouter:{model_id}" in model_ids


@pytest.mark.parametrize(
    ("requested", "use_mock_auto", "provider", "model"),
    [
        ("auto", False, LINNEX_LLM_PROVIDER, LINNEX_LLM_FREE_MODEL),
        ("auto", True, "mock", "mock-gpt-4"),
        ("openrouter:qwen/qwen3-coder:free", False, "openrouter", "qwen/qwen3-coder:free"),
        ("openrouter:qwen/qwen3-coder:free", True, "openrouter", "qwen/qwen3-coder:free"),
    ],
)
def test_llm_proxy_resolves_exact_selection(
    requested: str, use_mock_auto: bool, provider: str, model: str,
) -> None:
    resolved = resolve_chat_model(requested, use_mock_auto=use_mock_auto)
    assert resolved == ResolvedAIModel(
        capability=AICapability.LLM_CHAT,
        provider=provider,
        model=model,
        cost_origin="platform",
    )


@pytest.mark.parametrize(
    ("requested", "error_code"),
    [
        ("image-auto", "image_auto_wrong_endpoint"),
        ("lara:documents", "lara_model_wrong_path"),
        ("unknown", "llm_proxy_model_invalid"),
    ],
)
def test_other_endpoints_never_resolve_as_chat_models(requested: str, error_code: str) -> None:
    with pytest.raises(WsCommandError) as failure:
        _ = resolve_chat_model(requested, use_mock_auto=True)
    assert failure.value.error_code == error_code


def test_only_provider_rate_limit_reports_429() -> None:
    request = httpx2.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    response = httpx2.Response(429, request=request)
    assert is_rate_limit_error(
        httpx2.HTTPStatusError("429", request=request, response=response),
        provider="openrouter",
    )
    empty = LLMSelectionUnavailableError("free-pool: no models in cooldown")
    assert not is_rate_limit_error(empty, provider="openrouter")
    assert not is_rate_limit_error(RuntimeError("нет доступных model candidates"), provider="openrouter")
    issue = call_error(empty, "auto", provider="openrouter")
    assert issue.error_code == "llm_proxy_model_unavailable"
    assert "Сейчас нет подходящей модели" in issue.detail
    assert not is_rate_limit_error(ValueError("weird"), provider="openrouter")
    ok_response = httpx2.Response(500, request=request)
    assert not is_rate_limit_error(
        httpx2.HTTPStatusError("500", request=request, response=ok_response),
        provider="openrouter",
    )


def test_llm_proxy_call_error_rate_limit_and_generic() -> None:
    request = httpx2.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    response = httpx2.Response(429, request=request)
    rate_limited = call_error(
        httpx2.HTTPStatusError("429", request=request, response=response),
        "openrouter:qwen/qwen3-coder:free",
        provider="openrouter",
    )
    assert "Превышен лимит запросов" in rate_limited.detail
    assert "openrouter:qwen/qwen3-coder:free" in rate_limited.detail
    generic = call_error(ValueError("weird"), "auto", provider="openrouter")
    assert "временно недоступна" in generic.detail


@pytest.mark.parametrize("evidence", [
    {"input_tokens": -1, "output_tokens": 2}, {"input_tokens": 0, "output_tokens": False},
    {"input_tokens": 7, "prompt_tokens": 5, "output_tokens": 2},
    {"input_tokens": 7, "completion_tokens": 3, "output_tokens": 2},
    {"input_tokens": 7, "output_tokens": 2, "total_tokens": 10},
    {}, {"input_tokens": 2}, {"input_tokens": 2, "output_tokens": 0, "usage_unconfirmed": True},
    {"input_tokens": 2, "output_tokens": 1, "prompt_tokens_details": {"cached_tokens": 3}},
])
def test_uncertain_usage_never_becomes_an_empty_invoice(evidence: JsonObject) -> None:
    state = ProxyCallState(content_parts=["ok"])
    assert state.usage() is None
    state.apply_usage(evidence)
    assert state.usage() is None
    finish, done = finish_sse(state, completion_id="c1", response_model_id="auto", provider="openai")
    assert b'"usage"' not in finish and done.strip() == b"data: [DONE]"


def test_confirmed_zero_tokens_are_not_a_price() -> None:
    state = ProxyCallState()
    state.apply_usage({
        "prompt_tokens": 0, "completion_tokens": 0, "provider_reported_cost": 0.001,
        "provider_upstream_inference_cost": 0.0008,
    })
    assert state.usage() == {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}


def test_stream_llm_proxy_sse_emits_rate_limit_error() -> None:
    request = httpx2.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    state = ProxyCallState(
        input_tokens=7,
        output_tokens=3,
        stream_error=httpx2.HTTPStatusError(
            "429 Too Many Requests", request=request, response=httpx2.Response(429, request=request),
        ),
    )
    error, = finish_sse(
        state, completion_id="c1", response_model_id="openrouter:qwen/qwen3-coder:free",
        provider="openrouter",
    )
    payload = parse_json_object(error.removeprefix(b"data: "))
    assert set(payload) == {"error"}
    issue = require_json_object(payload["error"])
    assert issue["type"] == "rate_limit_error"
    assert issue["code"] == "llm_proxy_rate_limited"
    assert isinstance(issue["message"], str) and "Превышен лимит запросов" in issue["message"]


def test_stream_error_after_content_does_not_emit_success_or_provider_details() -> None:
    state = ProxyCallState(content_parts=["partial"], stream_error=ValueError("private detail"))
    error, = finish_sse(
        state, completion_id="c1", response_model_id="auto", provider="openrouter",
    )
    assert b"private detail" not in error
    payload = parse_json_object(error.removeprefix(b"data: "))
    assert set(payload) == {"error"}
    issue = require_json_object(payload["error"])
    assert issue["type"] == "api_error"
    assert issue["code"] == "llm_proxy_upstream"


def test_successful_stream_reports_usage_and_finishes_once() -> None:
    state = ProxyCallState(content_parts=["ok"])
    state.apply_usage({"input_tokens": 7, "output_tokens": 3, "provider_reported_cost": 0.002})
    finish, usage, done = finish_sse(
        state,
        completion_id="c1", response_model_id="auto", provider="openrouter",
    )
    assert parse_json_object(usage.removeprefix(b"data: "))["usage"] == {
        "prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10,
    }
    choices = require_json_array(parse_json_object(finish.removeprefix(b"data: "))["choices"])
    assert require_json_object(choices[0])["finish_reason"] == "stop"
    assert done.strip() == b"data: [DONE]"



@pytest.mark.parametrize("details", [
    {"cached_tokens": 80, "cache_write_tokens": 0},
    {"cached_tokens": 80, "cache_write_tokens": 5, "cache_write_5m_tokens": 3, "cache_write_1h_tokens": 2},
    {"cached_tokens": 80, "cache_write_tokens": 5, "cache_write_tokens_details": {"ttl_30m_tokens": 3, "ttl_12h_tokens": 2}},
])
def test_response_and_stream_keep_cache_usage_without_adding_to_total(details: JsonObject) -> None:
    state = ProxyCallState(content_parts=["ok"])
    state.apply_usage({
        "input_tokens": 100, "output_tokens": 2,
        "prompt_tokens_details": details,
    })
    expected = {
        "prompt_tokens": 100, "completion_tokens": 2, "total_tokens": 102,
        "prompt_tokens_details": details,
    }
    assert state.usage() == expected
    _, usage, _ = finish_sse(
        state, completion_id="c1", response_model_id="auto", provider="openrouter",
    )
    assert parse_json_object(usage.removeprefix(b"data: "))["usage"] == expected


@pytest.mark.parametrize("invalid", [True, False])
def test_invalid_result_never_emits_success(invalid: bool) -> None:
    state = ProxyCallState(tool_calls=[{"id": "internal-only"}] if invalid else [])
    code = "llm_proxy_invalid_tool_calls" if invalid else "llm_proxy_empty_response"
    with pytest.raises(WsCommandError) as failure:
        _ = state.result_tools(stream=False)
    assert failure.value.error_code == code
    event, = finish_sse(state, completion_id="c1", response_model_id="auto", provider="openrouter")
    assert b"internal-only" not in event
    payload = parse_json_object(event.removeprefix(b"data: "))
    assert set(payload) == {"error"}
    assert require_json_object(payload["error"])["code"] == code


def test_tool_call_preserves_original_provider_arguments() -> None:
    raw = '{ "id": 12345678901234567890 }'
    state = ProxyCallState(tool_calls=[{
        "id": "one", "name": "read", "function": {"name": "read", "arguments": raw},
        "arguments": {"id": 1.2345678901234567e19},
    }])
    assert state.result_tools(stream=False) == [{
        "id": "one", "type": "function", "function": {"name": "read", "arguments": raw},
    }]


def test_sdk_accumulates_parallel_calls_and_cache_details() -> None:
    arguments = ['{ "n":12345678901234567890 }', '{"text":"пример"}']
    state = ProxyCallState(tool_calls=[
        {"id": f"id{i}", "name": "lookup", "function": {"name": "lookup", "arguments": raw}}
        for i, raw in enumerate(arguments)
    ])
    split: JsonObject = {"ttl_30m_tokens": 3, "ttl_12h_tokens": 2}
    state.apply_usage({
        "input_tokens": 40, "output_tokens": 15,
        "prompt_tokens_details": {"cached_tokens": 32, "cache_write_tokens": 5, "cache_write_tokens_details": split},
    })

    def respond(request: httpx2.Request) -> httpx2.Response:
        assert request.url.host == "test.invalid"
        role = build_chat_completion_chunk(
            completion_id="c1", model_id="auto", delta={"role": "assistant", "content": ""},
        )
        events = finish_sse(state, completion_id="c1", response_model_id="auto", provider="openai")
        return httpx2.Response(
            200, headers={"content-type": "text/event-stream"}, content=sse_data_line(role) + b"".join(events),
        )

    with OpenAI(
        api_key="offline", base_url="https://test.invalid/v1", max_retries=0,
        http_client=DefaultHttpx2Client(transport=httpx2.MockTransport(respond), trust_env=False),
    ) as client, client.chat.completions.stream(model="auto", messages=[{"role": "user", "content": "test"}]) as stream:
        result = stream.get_final_completion()
    choice, = result.choices
    assert choice.finish_reason == "tool_calls"
    tools = choice.message.tool_calls
    assert tools and [tool.id for tool in tools] == ["id0", "id1"]
    assert [tool.function.arguments for tool in tools if tool.type == "function"] == arguments
    assert result.usage and result.usage.total_tokens == 55
    details = result.usage.prompt_tokens_details
    assert details and details.cached_tokens == 32
    assert details.to_dict()["cache_write_tokens_details"] == split
