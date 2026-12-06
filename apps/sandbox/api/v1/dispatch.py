"""Единственный HTTP-вход исполнения: язык в теле или в пути, дочерний процесс на loopback."""

from __future__ import annotations

from fastapi import APIRouter, Request, WebSocket
from fastapi.responses import Response

from apps.sandbox.di import Di
from core.capabilities.models import CodeExecutionRequest, CodeValidationRequest
from core.clients.service_websocket import proxy_service_websocket
from core.code_contract import CodeContractAnalyzeRequest
from core.http.client import ProxyStrategy, get_httpx_client
from core.sandbox.routing import (
    analyze_path,
    exec_path,
    lsp_prefix,
    validate_path,
    workload_name_for_language,
)

router = APIRouter(tags=["sandbox"])

_DROP_HEADERS = frozenset({"host", "content-length", "transfer-encoding", "connection"})
_EXEC_TIMEOUT_SECONDS = 180.0
_CALL_TIMEOUT_SECONDS = 120.0


def _forward_headers(request: Request) -> dict[str, str]:
    headers: dict[str, str] = {}
    for key, value in request.headers.items():
        if key.lower() in _DROP_HEADERS:
            continue
        headers[key] = value
    return headers


async def _forward(
    request: Request,
    *,
    url: str,
    body: bytes,
    timeout: float,
) -> Response:
    client = get_httpx_client(timeout=timeout, strategy=ProxyStrategy.DIRECT_ONLY)
    response = await client.request(
        request.method,
        url,
        content=body,
        headers=_forward_headers(request),
        params=list(request.query_params.multi_items()),
    )
    media_type = response.headers.get("content-type")
    return Response(
        content=response.content,
        status_code=response.status_code,
        media_type=media_type,
    )


def _child_url(di: Di, workload: str, path: str) -> str:
    return f"http://127.0.0.1:{di.supervisor.port_of(workload)}{path}"


@router.post("/exec")
async def execute(payload: CodeExecutionRequest, request: Request, di: Di) -> Response:
    workload = workload_name_for_language(payload.language)
    return await _forward(
        request,
        url=_child_url(di, workload, exec_path(payload.language)),
        body=payload.model_dump_json().encode(),
        timeout=_EXEC_TIMEOUT_SECONDS,
    )


@router.post("/validate")
async def validate(payload: CodeValidationRequest, request: Request, di: Di) -> Response:
    workload = workload_name_for_language(payload.language)
    return await _forward(
        request,
        url=_child_url(di, workload, validate_path(payload.language)),
        body=payload.model_dump_json().encode(),
        timeout=_CALL_TIMEOUT_SECONDS,
    )


@router.post("/analyze")
async def analyze(payload: CodeContractAnalyzeRequest, request: Request, di: Di) -> Response:
    workload = workload_name_for_language(payload.language)
    return await _forward(
        request,
        url=_child_url(di, workload, analyze_path(payload.language)),
        body=payload.model_dump_json().encode(),
        timeout=_CALL_TIMEOUT_SECONDS,
    )


@router.api_route(
    "/capabilities/{rest:path}",
    methods=["GET", "POST", "PUT", "DELETE"],
)
async def capabilities(rest: str, request: Request, di: Di) -> Response:
    raw = await request.body()
    return await _forward(
        request,
        url=_child_url(di, "capability", f"/capability/api/v1/capabilities/{rest}"),
        body=raw,
        timeout=_CALL_TIMEOUT_SECONDS,
    )


@router.api_route(
    "/guest/{rest:path}",
    methods=["GET", "POST", "PUT", "DELETE"],
)
async def guest(rest: str, request: Request, di: Di) -> Response:
    raw = await request.body()
    return await _forward(
        request,
        url=_child_url(di, "guest", f"/guest/api/v1/{rest}"),
        body=raw,
        timeout=_EXEC_TIMEOUT_SECONDS,
    )


@router.api_route(
    "/lsp/{language}/{rest:path}",
    methods=["GET", "POST", "DELETE"],
)
async def lsp_http(language: str, rest: str, request: Request, di: Di) -> Response:
    raw = await request.body()
    workload = workload_name_for_language(language)
    return await _forward(
        request,
        url=_child_url(di, workload, f"{lsp_prefix(language)}/{rest}"),
        body=raw,
        timeout=_CALL_TIMEOUT_SECONDS,
    )


@router.websocket("/lsp/{language}/ws/{session_id}")
async def lsp_ws(websocket: WebSocket, language: str, session_id: str, di: Di) -> None:
    workload = workload_name_for_language(language)
    port = di.supervisor.port_of(workload)
    await proxy_service_websocket(
        websocket,
        "sandbox",
        f"{lsp_prefix(language)}/ws/{session_id}",
        base_url=f"http://127.0.0.1:{port}",
    )
