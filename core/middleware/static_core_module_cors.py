"""
CORS для открытых ресурсов embed и публичных документов обнаружения MCP.
"""

from __future__ import annotations

from typing import override

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp

PUBLIC_EMBED_CORS_PREFIXES = (
    "/static/core",
    "/api/i18n/",
    "/api/platform/file-types",
)


class StaticCoreModuleCorsMiddleware(BaseHTTPMiddleware):
    """Добавляет Access-Control-Allow-Origin для публичных ресурсов embed без учёта общего CORSMiddleware."""

    def __init__(self, app: ASGIApp, *, public_documents: tuple[str, ...]) -> None:
        super().__init__(app)
        self._public_documents: tuple[str, ...] = public_documents

    @override
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        path = request.url.path
        # Exact metadata documents only. The MCP transport has its own origin checks.
        metadata = path in self._public_documents
        if not metadata and not any(path.startswith(prefix) for prefix in PUBLIC_EMBED_CORS_PREFIXES):
            return await call_next(request)

        allowed_headers = "Content-Type, If-None-Match" if metadata else "*"
        if request.method.upper() == "OPTIONS":
            return Response(
                status_code=204,
                headers={
                    "access-control-allow-origin": "*",
                    "access-control-allow-methods": "GET, HEAD, OPTIONS",
                    "access-control-allow-headers": allowed_headers,
                    "access-control-max-age": "86400",
                },
            )

        response = await call_next(request)
        if metadata:
            if request.method in {"GET", "HEAD"} and response.status_code in {200, 304}:
                if "access-control-allow-credentials" in response.headers:
                    del response.headers["access-control-allow-credentials"]
                response.headers["Access-Control-Allow-Origin"] = "*"
                response.headers["Access-Control-Allow-Methods"] = "GET, HEAD, OPTIONS"
                response.headers["Access-Control-Allow-Headers"] = allowed_headers
                response.headers["Access-Control-Expose-Headers"] = "ETag"
        elif response.headers.get("access-control-allow-origin") is None:
            response.headers["Access-Control-Allow-Origin"] = "*"
        return response
