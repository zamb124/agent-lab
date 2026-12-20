"""
Заголовки деплоя и сброс кэша браузера для статики и HTML (не для REST /api).
"""

import re
from pathlib import Path
from typing import override

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response
from starlette.staticfiles import StaticFiles

from core.config import get_settings

# Public bootstrap resources at stable URLs can change on the next deployment.
BOOTSTRAP_CACHE = "private, max-age=60, must-revalidate"

# scripts/build/ui.ts emits chunks/[name]-[hash].js, or _chunks for core page modules.
# Entry points, HTML, service workers and source maps have a different lifetime.
_VERSIONED_JS = re.compile(r"/_?chunks/[\w.-]+-[A-Z2-7]{8}\.js\Z", re.ASCII)


def _static_cache(request: Request, response: Response) -> str | None:
    if response.status_code not in (200, 304) or "cache-control" in response.headers:
        return None
    path = request.url.path
    if path == "/manifest.json" and not request.url.query:
        media = response.headers.get("content-type", "").split(";")[0]
        if media in ("application/json", "application/manifest+json") and "set-cookie" not in response.headers:
            return BOOTSTRAP_CACHE
    mount = request.scope.get("endpoint")
    if not isinstance(mount, StaticFiles) or mount.directory is None or "etag" not in response.headers:
        return None
    root = Path(mount.directory)
    if root.name in ("ui-dist", "embed-dist") and _VERSIONED_JS.search(path):
        return "private, max-age=31536000, immutable"
    if root.parts[-3:] == ("core", "frontend", "static") and path.startswith("/static/core/assets/fonts/") and path.endswith(".woff2"):
        return BOOTSTRAP_CACHE
    return None


def _should_set_no_cache(path: str) -> bool:
    if path in ("/health",) or path.endswith("/health"):
        return False
    if path.endswith("/openapi.json"):
        return False
    if "/api/" in path:
        return False
    if path in ("/docs", "/redoc"):
        return False
    if path.endswith("/docs") or path.endswith("/redoc"):
        return False
    if path.endswith("/ws") or "/ws/" in path:
        return False
    return True


class DeploymentHeadersMiddleware(BaseHTTPMiddleware):
    @override
    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        settings = get_settings()
        version = settings.server.deployment_version
        if version:
            response.headers["X-Deployment-Version"] = version
        if request.method in ("GET", "HEAD") and _should_set_no_cache(request.url.path):
            if policy := _static_cache(request, response):
                response.headers["Cache-Control"] = policy
            elif request.method == "GET" and "no-store" not in response.headers.get("cache-control", "").lower():
                response.headers["Cache-Control"] = "no-cache, must-revalidate"
        return response
