"""
Публичные маршруты PWA: manifest, service worker, offline-страница.
Файлы лежат в core/frontend/pwa/ и общие для всех сервисов.
"""

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from core.frontend.mobile_discovery import set_related_app
from core.types import parse_json_object


def platform_pwa_assets_dir(project_root: Path) -> Path:
    return project_root / "core" / "frontend" / "pwa"


def register_platform_pwa_routes(app: FastAPI, project_root: Path) -> None:
    """
    Регистрирует GET /manifest.json, /sw.js, /offline.html.
    При отсутствии файлов — исключение при старте приложения.

    Файлы привязки домена собираются вместе с UI из каталога продуктов.
    """
    pwa_dir = platform_pwa_assets_dir(project_root)
    manifest_path = pwa_dir / "manifest.json"
    sw_path = project_root / "core" / "frontend" / "embed-dist" / "pwa" / "sw.js"
    offline_path = pwa_dir / "offline.html"
    assetlinks_path = sw_path.with_name("assetlinks.json")
    aasa_path = sw_path.with_name("apple-app-site-association")

    if not manifest_path.is_file():
        raise FileNotFoundError(f"PWA manifest not found: {manifest_path}")
    if not sw_path.is_file():
        raise FileNotFoundError(f"PWA sw.js not found: {sw_path}")
    if not offline_path.is_file():
        raise FileNotFoundError(f"PWA offline.html not found: {offline_path}")

    for association in (assetlinks_path, aasa_path):
        if not association.is_file():
            raise FileNotFoundError(f"Mobile association not found: {association}")

    @app.get("/manifest.json")
    async def serve_manifest(request: Request) -> Response:
        if "package" in request.query_params:
            payload = parse_json_object(manifest_path.read_text(), "PWA manifest template")
            set_related_app(payload, request)
            return JSONResponse(payload, media_type="application/manifest+json")
        return FileResponse(
            manifest_path,
            media_type="application/manifest+json",
        )
    _ = serve_manifest

    @app.get("/sw.js")
    async def serve_service_worker() -> FileResponse:
        return FileResponse(
            sw_path,
            media_type="application/javascript",
            headers={
                "Service-Worker-Allowed": "/",
                "Cache-Control": "no-cache, no-store, must-revalidate",
            },
        )
    _ = serve_service_worker

    @app.get("/offline.html")
    async def serve_offline() -> FileResponse:
        return FileResponse(offline_path)
    _ = serve_offline

    @app.get("/.well-known/assetlinks.json")
    async def serve_asset_links() -> FileResponse:
        return FileResponse(assetlinks_path, media_type="application/json")

    @app.get("/.well-known/apple-app-site-association")
    async def serve_apple_app_site_association() -> FileResponse:
        return FileResponse(aasa_path, media_type="application/json")
