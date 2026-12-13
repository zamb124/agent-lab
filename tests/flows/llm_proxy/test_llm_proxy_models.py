"""Каталог моделей LLM proxy."""

from __future__ import annotations

import json

import httpx2
import pytest

from apps.flows.di import FlowsDi
from apps.flows.src.llm_proxy.proxy import (
    _build_usage_payload,
    _finish_llm_proxy_sse,
    _is_rate_limit_error,
    _llm_proxy_error_message,
    _LlmProxyCallState,
    _resolve_llm_proxy_model,
    _validate_requested_llm_proxy_model,
    read_llm_proxy_model_ids,
)
from core.ai.models import AIModelRecord, ResolvedAIModel
from core.ai.providers import (
    LINNEX_LLM_AUTO_MODEL,
    LINNEX_LLM_PROVIDER,
    AICapability,
)
from core.websocket import WsCommandError
from tests.flows.llm_proxy._helpers import company_id_from_auth_token, ensure_company_public_flows


def test_validate_requested_agent_model_rejects_unknown_model() -> None:
    allowed = {LINNEX_LLM_AUTO_MODEL, "openrouter:qwen/qwen3-coder:free"}
    with pytest.raises(WsCommandError) as exc_info:
        _ = _validate_requested_llm_proxy_model("anthropic:claude-3.5-sonnet", allowed)
    assert exc_info.value.code == "ws_invalid_payload"
    assert exc_info.value.error_code == "llm_proxy_model_not_allowed"


def test_validate_requested_agent_model_accepts_auto() -> None:
    allowed = {LINNEX_LLM_AUTO_MODEL}
    assert _validate_requested_llm_proxy_model("auto", allowed) == LINNEX_LLM_AUTO_MODEL


@pytest.mark.asyncio
async def test_read_llm_proxy_model_ids_uses_catalog_and_llm_models_service(
    di: FlowsDi,
    auth_token: str,
    unique_id: str,
) -> None:
    await ensure_company_public_flows(company_id_from_auth_token(auth_token), di)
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
        model_ids = await read_llm_proxy_model_ids(di.llm_models_service)
    finally:
        stored = await AIModelRecord.by_provider_and_model_id("openrouter", model_id)
        if stored is not None:
            _ = await stored.delete()

    assert len(model_ids) == len(set(model_ids))
    assert model_ids[0] == LINNEX_LLM_AUTO_MODEL
    assert "image-auto" in model_ids
    assert "lara:documents" in model_ids
    assert f"openrouter:{model_id}" in model_ids


@pytest.mark.parametrize(
    ("requested", "use_mock_auto", "provider", "model"),
    [
        ("auto", False, LINNEX_LLM_PROVIDER, LINNEX_LLM_AUTO_MODEL),
        ("auto", True, "mock", "mock-gpt-4"),
        ("openrouter:qwen/qwen3-coder:free", False, "openrouter", "qwen/qwen3-coder:free"),
        ("openrouter:qwen/qwen3-coder:free", True, "openrouter", "qwen/qwen3-coder:free"),
    ],
)
def test_llm_proxy_resolves_exact_selection(
    requested: str, use_mock_auto: bool, provider: str, model: str,
) -> None:
    resolved = _resolve_llm_proxy_model(requested, use_mock_auto=use_mock_auto)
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
        _ = _resolve_llm_proxy_model(requested, use_mock_auto=True)
    assert failure.value.error_code == error_code


def test_is_rate_limit_error_detects_429_and_cooldown() -> None:
    request = httpx2.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    response = httpx2.Response(429, request=request)
    assert _is_rate_limit_error(
        httpx2.HTTPStatusError("429", request=request, response=response),
        provider="openrouter",
    )
    assert _is_rate_limit_error(
        RuntimeError("LLM stream: нет доступных model candidates"),
        provider="openrouter",
    )
    assert not _is_rate_limit_error(ValueError("weird"), provider="openrouter")
    ok_response = httpx2.Response(500, request=request)
    assert not _is_rate_limit_error(
        httpx2.HTTPStatusError("500", request=request, response=ok_response),
        provider="openrouter",
    )


def test_llm_proxy_error_message_rate_limit_and_generic() -> None:
    request = httpx2.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    response = httpx2.Response(429, request=request)
    rate_limited = _llm_proxy_error_message(
        httpx2.HTTPStatusError("429", request=request, response=response),
        "openrouter:qwen/qwen3-coder:free",
        provider="openrouter",
    )
    assert "Превышен лимит запросов" in rate_limited
    assert "openrouter:qwen/qwen3-coder:free" in rate_limited
    generic = _llm_proxy_error_message(ValueError("weird"), "auto", provider="openrouter")
    assert "временно недоступна" in generic


def test_build_usage_payload_platform_includes_zero_cost() -> None:
    usage = _build_usage_payload(input_tokens=3, output_tokens=5, cost_origin="platform")
    assert usage == {
        "prompt_tokens": 3,
        "completion_tokens": 5,
        "total_tokens": 8,
        "cost": 0.0,
    }
    company_usage = _build_usage_payload(input_tokens=1, output_tokens=2, cost_origin="company")
    assert "cost" not in company_usage
    assert company_usage["total_tokens"] == 3


def test_stream_llm_proxy_sse_emits_rate_limit_error() -> None:
    request = httpx2.Request("POST", "https://openrouter.ai/api/v1/chat/completions")
    state = _LlmProxyCallState(
        input_tokens=7,
        output_tokens=3,
        stream_error=httpx2.HTTPStatusError(
            "429 Too Many Requests", request=request, response=httpx2.Response(429, request=request),
        ),
    )
    error, usage, finish, done = _finish_llm_proxy_sse(
        state, completion_id="c1", response_model_id="openrouter:qwen/qwen3-coder:free",
        provider="openrouter", cost_origin="platform",
    )
    assert "Превышен лимит запросов" in error.decode()
    assert json.loads(usage.removeprefix(b"data: "))["usage"] == {
        "prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10, "cost": 0.0,
    }
    assert json.loads(finish.removeprefix(b"data: "))["choices"][0]["finish_reason"] == "stop"
    assert done.strip() == b"data: [DONE]"
