"""
OpenAI-compatible LLM proxy для OnlyOffice AI и guest code_agent.

Тонкий HTTP adapter: parse OpenAI request → route → LLMClient / Lara A2A / ImageGenClient
→ OpenAI response codec. Execution-логика (messages, tools, LLM fallback chain,
billing spans) — только в ``LLMClient`` / ``core.ai``.
"""

from __future__ import annotations

import base64
import json
import time
from collections.abc import AsyncIterator
from typing import ClassVar, Literal
from urllib.parse import urlparse

import httpx2
from fastapi import HTTPException, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from pydantic_core import ErrorDetails
from starlette.responses import Response as StarletteResponse
from starlette.types import ExceptionHandler

from apps.flows.config import get_settings
from apps.flows.src.llm_proxy.auth import LlmProxyAuthResult
from apps.flows.src.llm_proxy.catalog import (
    read_llm_proxy_model_ids,
    resolve_chat_model,
    validate_requested_model,
)
from apps.flows.src.llm_proxy.completion import (
    ProxyCallState,
    call_error,
    command_error_body,
    error_type_for_status,
    finish_sse,
    require_error_provider,
)
from apps.flows.src.llm_proxy.lara_bridge import (
    run_lara_chat_completion,
)
from apps.flows.src.services.flow_ingress_service import FlowIngressService
from core.ai.llm_models_service import LLMModelsService
from core.ai.router_flow import ProxyTurn
from core.ai.runtime import LLMRuntime
from core.billing.exceptions import BillingBalanceBlockedError
from core.clients.image_gen import ImageGenClient, ImageGenSpec, require_image_gen_enabled
from core.clients.llm.client import LLMClient
from core.clients.llm.context_layer import openai_messages_to_a2a_messages
from core.clients.llm.mock import MockLLM
from core.clients.llm.openai_api_codec import (
    build_chat_completion,
    build_chat_completion_chunk,
    generate_chat_completion_id,
    openai_error_body,
    sse_data_line,
    sse_done_line,
)
from core.config.models import ImageGenConfig
from core.context import get_context
from core.files.object_store.gate import FileGate
from core.files.object_store.principals import SystemPrincipal
from core.files.service import FilesService
from core.logging import get_logger
from core.office.ai_settings import (
    IMAGE_AUTO_MODEL_ID,
    parse_lara_branch_model_id,
)
from core.types import (
    JsonArray,
    JsonObject,
    JsonValue,
    require_json_object,
)
from core.websocket import WsCommandError, command_failure_payload
from core.websocket.operation import ws_command_error_status

logger = get_logger(__name__)

_LLM_PROXY_PATH_PREFIX = "/flows/api/v1/llm/"


class _ProxyRequest(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)


class OpenAIChatMessage(_ProxyRequest):

    role: str
    content: str | JsonArray | None = None
    tool_calls: JsonArray | None = None
    tool_call_id: str | None = None
    name: str | None = None


class OpenAIChatCompletionsRequest(_ProxyRequest):
    """Explicit subset supported by the signed Flows adapter."""

    model: str
    messages: list[OpenAIChatMessage]
    stream: bool | None = False
    temperature: float | None = None
    max_tokens: int | None = None
    top_p: float | None = None
    frequency_penalty: float | None = None
    presence_penalty: float | None = None
    seed: int | None = None
    tools: JsonArray | None = None
    tool_choice: str | JsonObject | None = None
    response_format: JsonObject | None = None
    n: int | None = None


class OpenAIModelItem(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    id: str
    object: Literal["model"] = "model"
    created: int
    owned_by: str = "linnex"


class OpenAIModelsResponse(BaseModel):
    model_config: ClassVar[ConfigDict] = ConfigDict(extra="forbid")

    object: Literal["list"] = "list"
    data: list[OpenAIModelItem]


class OpenAIImagesGenerationsRequest(_ProxyRequest):
    model: str = IMAGE_AUTO_MODEL_ID
    prompt: str = Field(min_length=1)
    n: int | None = 1
    size: str | None = None
    response_format: Literal["url", "b64_json"] | None = "b64_json"


class OnlyOfficeLlmProxyEnvelope(_ProxyRequest):
    """Тело OnlyOffice AI plugin proxy: unwrap → target OpenAI path."""

    target: str = Field(min_length=1)
    method: str = Field(min_length=1)
    headers: dict[str, str] | None = None
    data: str | JsonObject | None = None


def parse_proxy_data[T: _ProxyRequest](schema: type[T], payload: JsonObject) -> T:
    """Apply the direct route's validation contract to an unwrapped Office request."""
    try:
        return schema.model_validate(payload)
    except ValidationError as exc:
        raise RequestValidationError(exc.errors(include_input=False, include_context=False, include_url=False)) from None


async def _llm_proxy_validation_handler(request: Request, exc: Exception) -> StarletteResponse:
    if not isinstance(exc, RequestValidationError):
        raise exc
    if not request.url.path.startswith(_LLM_PROXY_PATH_PREFIX):
        return await request_validation_exception_handler(request, exc)
    # Locations can contain attacker-controlled keys. Only echo known field names and array positions.
    fields = {
        *OpenAIChatCompletionsRequest.model_fields, *OpenAIChatMessage.model_fields,
        *OpenAIImagesGenerationsRequest.model_fields, *OnlyOfficeLlmProxyEnvelope.model_fields,
        "models", "provider", "plugins", "fallback_models", "routing", "stream_options",
    }
    errors = exc.errors()
    error: ErrorDetails | None = errors[0] if errors else None
    location = error["loc"] if error else ()
    path = ".".join(str(part) for part in location if isinstance(part, int) or part in fields)
    if error and error["type"] == "extra_forbidden":
        detail = "Unsupported field. Flows accepts only documented fields and does not apply routing extensions."
    elif error and error["type"] == "missing":
        detail = "Required field is missing."
    else:
        detail = "Invalid request. Check JSON syntax and field types."
    return JSONResponse(
        status_code=400,
        content=openai_error_body(
            message=f"{path}: {detail}" if path else detail,
            error_type=error_type_for_status(400), code="llm_proxy_invalid_request",
        ),
    )


def _http_exception_message(detail: JsonValue) -> str:
    if isinstance(detail, str):
        return detail
    return json.dumps(detail, ensure_ascii=False)


async def _llm_proxy_http_exception_handler(
    request: Request,
    exc: Exception,
) -> StarletteResponse:
    if not isinstance(exc, HTTPException):
        raise exc
    if not request.url.path.startswith(_LLM_PROXY_PATH_PREFIX):
        return await http_exception_handler(request, exc)
    headers = exc.headers
    return JSONResponse(
        status_code=exc.status_code,
        content=openai_error_body(
            message=_http_exception_message(exc.detail),
            error_type=error_type_for_status(exc.status_code),
            code=str(exc.status_code),
        ),
        headers=dict(headers) if headers is not None else None,
    )


async def _llm_proxy_ws_command_error_handler(
    request: Request,
    exc: Exception,
) -> StarletteResponse:
    if not isinstance(exc, WsCommandError):
        raise exc
    status_code = ws_command_error_status(exc)
    if not request.url.path.startswith(_LLM_PROXY_PATH_PREFIX):
        return JSONResponse(status_code=status_code, content=command_failure_payload(exc))
    return JSONResponse(
        status_code=status_code,
        content=command_error_body(exc),
    )


# OpenAI/OR error envelope ``{"error":{message,type,code}}`` для LLM proxy surface —
# внешняя wire-спека, подключается через `create_service_app(extra_exception_handlers=...)`.
LLM_PROXY_EXCEPTION_HANDLERS: tuple[tuple[type[Exception], ExceptionHandler], ...] = (
    (RequestValidationError, _llm_proxy_validation_handler),
    (WsCommandError, _llm_proxy_ws_command_error_handler),
    (HTTPException, _llm_proxy_http_exception_handler),
)


def _messages_to_openai_json(messages: list[OpenAIChatMessage]) -> list[JsonObject]:
    openai_messages: list[JsonObject] = []
    for message in messages:
        payload: JsonObject = {"role": message.role}
        if message.content is not None:
            payload["content"] = message.content
        if message.tool_calls is not None:
            payload["tool_calls"] = message.tool_calls
        if message.tool_call_id is not None:
            payload["tool_call_id"] = message.tool_call_id
        if message.name is not None:
            payload["name"] = message.name
        openai_messages.append(payload)
    return openai_messages


def _tools_schema(tools: JsonArray | None) -> list[JsonObject] | None:
    if tools is None:
        return None
    schema: list[JsonObject] = []
    for tool_item in tools:
        if not isinstance(tool_item, dict):
            continue
        schema.append(require_json_object(tool_item, "llm_proxy.tools[]"))
    return schema if schema else None


def _stream_extra_body(body: OpenAIChatCompletionsRequest) -> JsonObject | None:
    if body.tool_choice is None:
        return None
    return {"tool_choice": body.tool_choice}


async def _iter_llm_proxy_content_deltas(
    *,
    body: OpenAIChatCompletionsRequest,
    llm: LLMClient | MockLLM,
    turn: ProxyTurn,
) -> AsyncIterator[str | ProxyCallState]:
    """
    Единый путь LLMClient.stream: yield content deltas, финальный yield — состояние вызова.

    Platform LLM context layer не включается (``llm_context=None``): клиент передаёт готовые OpenAI messages.
    """
    openai_messages = _messages_to_openai_json(body.messages)
    a2a_messages = openai_messages_to_a2a_messages(openai_messages)
    tools_schema = _tools_schema(body.tools)
    extra_body = _stream_extra_body(body)
    state = ProxyCallState()

    try:
        async for event in llm.stream(
            a2a_messages,
            flow_turn=turn,
            tools=tools_schema,
            max_tokens=body.max_tokens,
            temperature=body.temperature,
            top_p=body.top_p,
            frequency_penalty=body.frequency_penalty,
            presence_penalty=body.presence_penalty,
            seed=body.seed,
            response_format=body.response_format,
            extra_body=extra_body,
            llm_context=None,
        ):
            before = len(state.content_parts)
            state.observe_stream_event(event)
            for text in state.content_parts[before:]:
                if text:
                    yield text
    except Exception as exc:
        state.stream_error = exc
        logger.warning(
            "llm_proxy.stream_failed",
            requested_model=body.model,
            error_type=type(exc).__name__,
        )

    yield state


async def _run_llm_proxy_call(
    *,
    body: OpenAIChatCompletionsRequest,
    llm: LLMClient | MockLLM,
    turn: ProxyTurn,
) -> ProxyCallState:
    state: ProxyCallState | None = None
    async for item in _iter_llm_proxy_content_deltas(
        body=body,
        llm=llm, turn=turn,
    ):
        if isinstance(item, ProxyCallState):
            state = item
    if state is None:
        raise RuntimeError("LLM proxy call produced no final state")
    if state.stream_error is not None:
        raise state.stream_error
    return state


async def _stream_llm_proxy_sse(
    *,
    body: OpenAIChatCompletionsRequest,
    llm: LLMClient | MockLLM,
    turn: ProxyTurn,
    response_model_id: str,
) -> AsyncIterator[bytes]:
    completion_id = generate_chat_completion_id()
    yield sse_data_line(
        build_chat_completion_chunk(
            completion_id=completion_id,
            model_id=response_model_id,
            delta={"role": "assistant", "content": ""},
        )
    )

    state: ProxyCallState | None = None
    async for item in _iter_llm_proxy_content_deltas(
        body=body,
        llm=llm, turn=turn,
    ):
        if isinstance(item, str):
            yield sse_data_line(
                build_chat_completion_chunk(
                    completion_id=completion_id,
                    model_id=response_model_id,
                    delta={"content": item},
                )
            )
        else:
            state = item

    if state is None:
        raise RuntimeError("LLM proxy stream produced no final state")

    for chunk in finish_sse(
        state,
        completion_id=completion_id,
        response_model_id=response_model_id,
        provider=llm.llm_provider,
    ):
        yield chunk


async def _stream_lara_sse(*, model_id: str, content: str) -> AsyncIterator[bytes]:
    completion_id = generate_chat_completion_id()
    yield sse_data_line(
        build_chat_completion_chunk(
            completion_id=completion_id,
            model_id=model_id,
            delta={"role": "assistant", "content": content},
            finish_reason=None,
        )
    )
    yield sse_data_line(
        build_chat_completion_chunk(
            completion_id=completion_id,
            model_id=model_id,
            delta={},
            finish_reason="stop",
        )
    )
    yield sse_done_line()


async def _file_id_to_b64_json(files_service: FilesService, file_id: str) -> str:
    try:
        file_record = await files_service.get(file_id)
    except ValueError as exc:
        raise WsCommandError(
            "upstream",
            f"generated file {file_id} not found",
            error_code="generated_file_not_found",
            error_params={"file_id": file_id},
        ) from exc
    if file_record.company_id is None or file_record.company_id == "":
        raise WsCommandError(
            "upstream",
            f"generated file {file_id} has no company_id",
            error_code="generated_file_not_found",
            error_params={"file_id": file_id},
        )
    handle = await FileGate().open_record(
        file_record,
        SystemPrincipal(company_id=file_record.company_id),
    )
    file_bytes = await handle.read_bytes()
    if not file_bytes:
        raise WsCommandError(
            "upstream",
            f"file {file_id} is empty",
            error_code="generated_file_empty",
            error_params={"file_id": file_id},
        )
    return base64.b64encode(file_bytes).decode("ascii")


def proxy_target_path(target: str) -> str:
    parsed = urlparse(target.strip())
    path = parsed.path if parsed.scheme else target.strip()
    if not path.startswith("/"):
        path = f"/{path}"
    marker = "/llm/v1/"
    idx = path.find(marker)
    if idx < 0:
        raise WsCommandError(
            "ws_invalid_payload",
            "proxy target must point to /flows/api/v1/llm/v1/…",
            error_code="llm_proxy_target_invalid",
        )
    return path[idx + len(marker) :].strip("/")


def _validate_chat_request_n(body: OpenAIChatCompletionsRequest) -> None:
    if body.n is None or body.n == 1:
        return
    raise WsCommandError(
        "ws_invalid_payload",
        "n > 1 is not supported by LLM proxy",
        error_code="llm_proxy_n_unsupported",
    )


async def dispatch_chat_completions(
    *,
    body: OpenAIChatCompletionsRequest,
    auth: LlmProxyAuthResult,
    request: Request,
    llm_models_service: LLMModelsService,
    flow_ingress_service: FlowIngressService,
    llm_runtime: LLMRuntime,
) -> JSONResponse | StreamingResponse:
    if not body.messages:
        raise WsCommandError(
            "ws_invalid_payload",
            "messages is required",
            error_code="llm_proxy_messages_required",
        )
    _validate_chat_request_n(body)

    model_ids = await read_llm_proxy_model_ids(llm_models_service, requested=body.model)
    requested_model = validate_requested_model(body.model, set(model_ids))
    logger.info(
        "llm_proxy.request",
        requested_model=body.model,
        stream=bool(body.stream),
        messages_count=len(body.messages),
        auth_kind=auth.scope.kind,
    )

    lara_branch = parse_lara_branch_model_id(requested_model)
    if lara_branch is not None:
        context = get_context()
        if context is None:
            raise WsCommandError(
                "unauthorized",
                "context is not set",
                error_code="context_not_set",
            )
        channel = flow_ingress_service.channel("lara", context=context)
        content = await run_lara_chat_completion(
            channel,
            model_id=requested_model,
            openai_messages=_messages_to_openai_json(body.messages),
            office_ai=auth.office_ai,
        )
        if body.stream:
            return StreamingResponse(
                _stream_lara_sse(model_id=requested_model, content=content),
                media_type="text/event-stream",
            )
        return JSONResponse(
            build_chat_completion(
                completion_id=generate_chat_completion_id(),
                model_id=requested_model,
                content=content,
                tool_calls=None,
                finish_reason="stop",
                usage=None,
                system_fingerprint=None,
            )
        )

    resolved = resolve_chat_model(
        requested_model, use_mock_auto=get_settings().llm_proxy_use_mock_auto,
    )
    turn = auth.chat_turn(request)
    llm = llm_runtime.client_from_ai_model(
        resolved,
        max_tokens=body.max_tokens,
        temperature=body.temperature,
        top_p=body.top_p,
        frequency_penalty=body.frequency_penalty,
        presence_penalty=body.presence_penalty,
        seed=body.seed,
    )

    response_model_id = requested_model
    if body.stream:
        return StreamingResponse(
            _stream_llm_proxy_sse(
                body=body,
                llm=llm, turn=turn,
                response_model_id=response_model_id,
            ),
            media_type="text/event-stream",
        )

    try:
        state = await _run_llm_proxy_call(
            body=body,
            llm=llm, turn=turn,
        )
    except Exception as exc:
        logger.warning(
            "llm_proxy.call_failed",
            requested_model=body.model,
            error_type=type(exc).__name__,
        )
        error_provider = require_error_provider(resolved.provider)
        raise call_error(exc, response_model_id, provider=error_provider) from exc
    tool_calls_json = state.result_tools(stream=False)
    finish_reason = "tool_calls" if tool_calls_json else "stop"
    return JSONResponse(
        build_chat_completion(
            completion_id=generate_chat_completion_id(),
            model_id=response_model_id,
            content=state.content,
            tool_calls=tool_calls_json,
            finish_reason=finish_reason,
            usage=state.usage(),
            system_fingerprint=None,
        )
    )


async def dispatch_images_generations(
    *,
    body: OpenAIImagesGenerationsRequest,
    turn: ProxyTurn,
    files_service: FilesService,
    llm_runtime: LLMRuntime,
    image_gen: ImageGenConfig,
) -> JSONResponse:
    model_id = body.model
    if model_id != IMAGE_AUTO_MODEL_ID:
        raise WsCommandError(
            "ws_invalid_payload",
            f"images/generations supports only model={IMAGE_AUTO_MODEL_ID!r}",
            error_code="image_gen_model_invalid",
        )
    num_images = body.n if body.n is not None else 1
    if num_images < 1 or num_images > 4:
        raise WsCommandError(
            "ws_invalid_payload",
            "n must be in range 1..4",
            error_code="image_gen_n_invalid",
        )

    try:
        require_image_gen_enabled(image_gen, usage="images.generations")
        image_result = await ImageGenClient(llm_runtime, image_gen).generate(
            ImageGenSpec(prompt=body.prompt, count=num_images, size=body.size), turn=turn
        )
        file_ids = image_result.file_ids
    except BillingBalanceBlockedError as exc:
        raise WsCommandError(
            "forbidden",
            str(exc),
            error_code="billing_balance_blocked",
        ) from exc
    except ValueError as exc:
        raise WsCommandError(
            "unavailable",
            str(exc),
            error_code="image_gen_unavailable",
        ) from exc
    except (RuntimeError, OSError, httpx2.HTTPError) as exc:
        raise call_error(exc, model_id, provider="router") from exc
    if not file_ids:
        raise WsCommandError(
            "upstream",
            "image_gen returned no files",
            error_code="image_gen_empty",
        )

    response_format = body.response_format if body.response_format is not None else "b64_json"
    data_items: list[JsonObject] = []
    for file_id in file_ids:
        if response_format == "b64_json":
            data_items.append({"b64_json": await _file_id_to_b64_json(files_service, file_id)})
        else:
            try:
                record = await files_service.get(file_id)
            except ValueError as exc:
                raise WsCommandError(
                    "upstream",
                    f"generated file {file_id} not found",
                    error_code="generated_file_not_found",
                    error_params={"file_id": file_id},
                ) from exc
            data_items.append({"url": record.url})
    return JSONResponse({"created": int(time.time()), "data": data_items})
