"""HTTP API Sandbox."""

from fastapi import APIRouter, Request
from opentelemetry import context as otel_context
from opentelemetry.propagate import extract as otel_extract

from apps.sandbox.capability.services.execution_budget import ExecutionDeadlineExceeded
from apps.sandbox.di import Di
from core.capabilities import (
    CapabilityCallRequest,
    CapabilityCallResponse,
    CapabilityDocumentation,
    CapabilityLanguage,
    CapabilityManifest,
)
from core.capabilities.cancellation import ExecutionCancelled
from core.clients.service_client import ServiceClientError
from core.config.testing import is_testing
from core.types import JsonObject
from core.websocket import (
    WsCommandError,
    raise_conflict,
    raise_forbidden,
    raise_invalid,
    raise_not_found,
    raise_upstream,
)

router = APIRouter(prefix="/capabilities", tags=["capabilities"])

_PEER_CLIENT_TRANSPORT: dict[int, tuple[str, str]] = {
    400: ("ws_invalid_payload", "ws_invalid_payload"),
    401: ("unauthorized", "unauthorized"),
    403: ("forbidden", "forbidden"),
    404: ("not_found", "not_found"),
    409: ("conflict", "conflict"),
    410: ("gone", "gone"),
    422: ("unprocessable", "ws_invalid_payload"),
    429: ("rate_limited", "rate_limited"),
}


def _raise_peer_client_error(exc: ServiceClientError, status_code: int) -> None:
    transport, error_code = _PEER_CLIENT_TRANSPORT.get(
        status_code,
        ("ws_invalid_payload", "ws_invalid_payload"),
    )
    payload = exc.http_detail()
    error_params: JsonObject | None = None
    if isinstance(payload, dict):
        detail = "Capability call was rejected by the peer service"
        error_params = payload
    elif isinstance(payload, str) and payload != "":
        detail = payload
    else:
        detail = f"Capability call was rejected with HTTP {status_code}"
    raise WsCommandError(
        transport,
        detail,
        error_code=error_code,
        error_params=error_params,
    ) from exc


@router.get("/manifest", response_model=CapabilityManifest)
async def get_manifest(di: Di) -> CapabilityManifest:
    return await di.capability_registry.manifest()


@router.get("/documentation", response_model=CapabilityDocumentation)
async def get_documentation(
    di: Di,
    language: CapabilityLanguage | None = None,
) -> CapabilityDocumentation:
    return await di.capability_registry.documentation(language=language)


@router.post("/call", response_model=CapabilityCallResponse)
async def call_capability(
    di: Di,
    request: CapabilityCallRequest,
    http_request: Request,
) -> CapabilityCallResponse:
    # W3C traceparent от вызывающего (flows runner через ServiceClient): спаны
    # capability и вложенных операций продолжают OTEL-дерево родителя.
    otel_token = otel_context.attach(otel_extract(http_request.headers))
    try:
        return await di.capability_registry.call(request)
    except (ExecutionCancelled, ExecutionDeadlineExceeded) as exc:
        raise_conflict(exc)
    except PermissionError as exc:
        raise_forbidden(exc)
    except ValueError as exc:
        detail = str(exc)
        if not detail:
            raise
        raise WsCommandError(
            "ws_invalid_payload",
            detail,
            error_code="ws_invalid_payload",
        ) from exc
    except ServiceClientError as exc:
        # 4xx peer (например tool-runtime 422) — не маскировать под 500 gateway.
        status_code = exc.status_code
        if status_code is not None and 400 <= status_code < 500:
            _raise_peer_client_error(exc, status_code)
        raise
    finally:
        otel_context.detach(otel_token)
@router.post("/echo")
async def post_testing_echo(payload: JsonObject) -> JsonObject:
    """Echo-endpoint тестового контура: единственный POST-positive target в sandbox.

    Внешний интернет в тестах недоступен, а SSRF пропускает только origin самого
    gateway: без echo-endpoint ни один тест (и ни один пример библиотеки) не может
    исполнить POST с JSON-телом успешно. В production — not_found.
    """
    if not is_testing():
        raise_not_found(ValueError("testing echo endpoint is not available outside the testing environment"))
    return {"method": "POST", "echo": payload}


_TESTING_PAGINATED_ITEMS: list[JsonObject] = [
    {"id": index, "name": f"item-{index}", "price": index * 100.0} for index in range(1, 8)
]


@router.get("/testing-paginated")
async def get_testing_paginated(page: int = 1, per_page: int = 3) -> JsonObject:
    """Pagination-positive target тестового контура: детерминированный набор из 7 items.

    Примеры библиотеки с пагинацией не могут целиться во внешний интернет (в тестах
    недоступен, SSRF пропускает только origin gateway): endpoint отдаёт страницы
    с has_more — ровно контракт типичного внешнего API. В production — not_found.
    """
    if not is_testing():
        raise_not_found(ValueError("testing endpoint is not available outside the testing environment"))
    if page < 1 or not 1 <= per_page <= 100:
        raise_invalid(ValueError("page must be >= 1 and per_page in 1..100"))
    start = (page - 1) * per_page
    chunk = _TESTING_PAGINATED_ITEMS[start:start + per_page]
    return {
        "items": chunk,
        "page": page,
        "per_page": per_page,
        "total": len(_TESTING_PAGINATED_ITEMS),
        "has_more": start + per_page < len(_TESTING_PAGINATED_ITEMS),
    }


@router.get("/testing-flaky")
async def get_testing_flaky(attempt: int = 1) -> JsonObject:
    """Flaky-positive target тестового контура: 500 пока attempt < 3, успех с третьей попытки.

    Номер попытки клиент передаёт явно — endpoint без состояния, но retry-пример
    библиотеки исполняет реальный цикл повторов: первая и вторая попытки падают,
    третья успешна, и ответ фиксирует число попыток для assertion'а теста.
    В production — not_found.
    """
    if not is_testing():
        raise_not_found(ValueError("testing endpoint is not available outside the testing environment"))
    if attempt < 3:
        raise_upstream(ValueError(f"simulated transient failure on attempt {attempt}"))
    return {"ok": True, "attempt": attempt, "message": "recovered on attempt 3"}
