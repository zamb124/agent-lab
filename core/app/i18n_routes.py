"""Публичные маршруты загрузки JSON-переводов для SPA на всех сервисах."""

from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse, Response

from core.middleware.deployment_headers import BOOTSTRAP_CACHE
from core.types import parse_json_object

_SUPPORTED_LOCALES = frozenset({"ru", "en"})


@lru_cache(maxsize=len(_SUPPORTED_LOCALES))
def _bundle(files: tuple[tuple[Path, int, int, int], ...]) -> bytes:
    """Cache only immutable bytes. Headers and CORS are per request."""
    return bytes(JSONResponse(content={
        path.stem: parse_json_object(path.read_bytes(), f"i18n.{path.parent.name}.{path.stem}")
        for path, *_ in files
    }).body)


def register_platform_i18n_routes(app: FastAPI, project_root: Path) -> None:
    """
    Регистрирует GET /api/i18n/{locale} — объединённые namespace из
    core/i18n/translations/{locale}/*.json (файлы с префиксом _ пропускаются).
    """

    translations_root = project_root / "core" / "i18n" / "translations"

    # FastAPI dispatches synchronous routes to the worker pool. Directory
    # scans and cold JSON parsing must not block concurrent auth requests.
    def get_translations(locale: str) -> Response:
        if locale not in _SUPPORTED_LOCALES:
            raise HTTPException(status_code=400, detail="Unsupported locale")

        translations_path = translations_root / locale
        if not translations_path.is_dir():
            raise HTTPException(
                status_code=404,
                detail=f"Translations not found for locale: {locale}",
            )

        files: list[tuple[Path, int, int, int]] = []
        for path in sorted(translations_path.glob("*.json")):
            if path.stem.startswith("_"):
                continue
            stat = path.stat()
            files.append((path, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino))
        return Response(_bundle(tuple(files)), media_type="application/json", headers={"Cache-Control": BOOTSTRAP_CACHE})

    app.add_api_route("/api/i18n/{locale}", get_translations, methods=["GET"])
