"""OpenAI completion outcomes shared by JSON and event streams."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

from core.ai.provider_error import (
    AIProviderErrorClass,
    classify_ai_provider_error,
    router_error_code,
)
from core.clients.llm.billing import LLMCallMeter
from core.clients.llm.errors import LLMStreamIncompleteError
from core.clients.llm.messages import LLMToolCall
from core.clients.llm.openai_api_codec import (
    build_chat_completion_chunk,
    build_chat_completion_usage_chunk,
    build_openai_usage,
    build_tool_call,
    openai_error_body,
    sse_data_line,
    sse_done_line,
)
from core.i18n import t
from core.types import JsonObject
from core.websocket import WsCommandError
from core.websocket.operation import ws_command_error_status


def error_type_for_status(status_code: int) -> str:
    if status_code == 401:
        return "authentication_error"
    if status_code == 403:
        return "permission_error"
    if status_code == 429:
        return "rate_limit_error"
    if status_code >= 500:
        return "api_error"
    return "invalid_request_error"


def command_error_body(exc: WsCommandError) -> JsonObject:
    return openai_error_body(
        message=exc.detail,
        error_type=error_type_for_status(ws_command_error_status(exc)),
        code=exc.error_code,
    )


@dataclass
class ProxyCallState(LLMCallMeter):
    stream_error: Exception | None = None

    def usage(self) -> JsonObject | None:
        # Billing owns the actual charge. Provider cost is not the customer's price.
        if self.usage_issue is not None:
            return None
        return build_openai_usage(
            prompt_tokens=self.input_tokens, completion_tokens=self.output_tokens, cache=self.cache,
        )

    def result_tools(self, *, stream: bool) -> list[JsonObject] | None:
        if not self.tool_calls:
            if not any(self.content_parts):
                raise WsCommandError(
                    "upstream", t("flows.llm_proxy.empty"), error_code="llm_proxy_empty_response",
                )
            return None
        try:
            return [build_tool_call(LLMToolCall.model_validate(call), index=i if stream else None)
                    for i, call in enumerate(self.tool_calls)]
        except ValueError as exc:
            raise WsCommandError(
                "upstream", t("flows.llm_proxy.invalid_tools"), error_code="llm_proxy_invalid_tool_calls",
            ) from exc


def require_error_provider(provider: str | None) -> str:
    if provider is None or not provider.strip():
        raise ValueError("llm_proxy: provider is required for error classification")
    return provider


def _llm_proxy_error_provider(state: ProxyCallState, fallback_provider: str | None) -> str:
    runtime_provider = state.resolved_provider
    if runtime_provider is not None and runtime_provider.strip():
        return runtime_provider
    return require_error_provider(fallback_provider)


def _llm_proxy_pool_exhausted(exc: Exception) -> bool:
    if not isinstance(exc, RuntimeError):
        return False
    error_text = str(exc).lower()
    return "cooldown" in error_text or "нет доступных" in error_text or "free-pool" in error_text


def is_rate_limit_error(exc: Exception, *, provider: str) -> bool:
    if _llm_proxy_pool_exhausted(exc):
        return True
    record = classify_ai_provider_error(provider, exc)
    return record.error_class == AIProviderErrorClass.RATE_LIMITED


def call_error(exc: Exception, model: str, *, provider: str) -> WsCommandError:
    code = "outcome_unknown" if isinstance(exc, LLMStreamIncompleteError) else router_error_code(exc)
    if code in ("operation_already_admitted", "operation_conflict"):
        return WsCommandError("conflict", t("flows.llm_proxy.duplicate"), error_code=code)
    if code == "access_denied":
        return WsCommandError("forbidden", t("flows.llm_proxy.route_denied"), error_code=code)
    if code in ("company_budget_exceeded", "project_daily_limit_exceeded", "insufficient_balance"):
        return WsCommandError("forbidden", t("flows.llm_proxy.budget"), error_code=code)
    if code in ("outcome_unknown", "upstream_outcome_unknown"):
        return WsCommandError("upstream", t("flows.llm_proxy.unknown"), error_code=code)
    if is_rate_limit_error(exc, provider=provider):
        return WsCommandError(
            "rate_limited",
            t("flows.llm_proxy.rate_limited", model=model),
            error_code="llm_proxy_rate_limited",
        )
    return WsCommandError(
        "upstream",
        t("flows.llm_proxy.upstream"),
        error_code="llm_proxy_upstream",
    )


def finish_sse(
    state: ProxyCallState,
    *,
    completion_id: str,
    response_model_id: str,
    provider: str | None,
) -> Iterator[bytes]:
    """Сериализация результата, статистики и единственного завершения потока."""
    delta: JsonObject = {}
    finish_reason = "stop"
    if state.stream_error is not None:
        error = call_error(
            state.stream_error,
            response_model_id,
            provider=_llm_proxy_error_provider(state, provider),
        )
        yield sse_data_line(command_error_body(error))
        return
    try:
        tool_calls = state.result_tools(stream=True)
    except WsCommandError as exc:
        yield sse_data_line(command_error_body(exc))
        return
    if tool_calls:
        delta["tool_calls"] = list(tool_calls)
        finish_reason = "tool_calls"

    if delta:
        yield sse_data_line(
            build_chat_completion_chunk(
                completion_id=completion_id, model_id=response_model_id, delta=delta,
            )
        )

    yield sse_data_line(
        build_chat_completion_chunk(
            completion_id=completion_id,
            model_id=response_model_id,
            delta={},
            finish_reason=finish_reason,
        )
    )
    if (usage := state.usage()) is not None:
        yield sse_data_line(
            build_chat_completion_usage_chunk(
                completion_id=completion_id, model_id=response_model_id, usage=usage,
            )
        )
    yield sse_done_line()
