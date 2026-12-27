"""HTTP policy for the exact public MCP resource, outside general SPA CORS."""

from typing import override

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.types import Receive, Scope, Send

from core.identity.mcp_clients import RESOURCE_PATH
from core.middleware.auth.company_resolver import mcp_issuer

_ALLOWED_HEADERS = frozenset({
    "accept", "authorization", "content-type", "mcp-protocol-version", "mcp-method",
    "mcp-name", "mcp-session-id", "last-event-id",
})


class McpTransport(BaseHTTPMiddleware):
    @override
    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] != RESOURCE_PATH:
            await self.app(scope, receive, send)
            return
        await super().__call__(scope, receive, send)

    @override
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        try:
            origin = mcp_issuer(request)
        except ValueError:
            return Response(status_code=400, headers={"Cache-Control": "no-store"})

        origins = request.headers.getlist("origin")
        same_origin = origins == [origin]
        if origins and not same_origin:
            response = Response(status_code=403)
        elif request.method == "OPTIONS":
            requested = {
                name.strip().lower()
                for line in request.headers.getlist("access-control-request-headers")
                for name in line.split(",") if name.strip()
            }
            if (
                not same_origin
                or request.headers.getlist("access-control-request-method") != ["POST"]
                or not requested <= _ALLOWED_HEADERS
            ):
                response = Response(status_code=403)
            else:
                response = Response(status_code=204, headers={
                    "Access-Control-Allow-Methods": "POST",
                    "Access-Control-Allow-Headers": ", ".join(sorted(_ALLOWED_HEADERS)),
                })
        elif request.method != "POST":
            response = Response(status_code=405, headers={"Allow": "POST"})
        elif (
            len(request.headers.getlist("content-type")) != 1
            or request.headers["content-type"].partition(";")[0].strip().lower() != "application/json"
        ):
            response = Response(status_code=415)
        else:
            response = await call_next(request)

        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers.add_vary_header("Origin")
        if origin.startswith("https://"):
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        if same_origin:
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Expose-Headers"] = "WWW-Authenticate, Retry-After"
        return response
