"""Публичные переводы всех сервисов и обновление словарей на диске."""

from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx2 import ASGITransport, AsyncClient

from core.app.i18n_routes import register_platform_i18n_routes
from core.types import parse_json_object, require_json_object

pytestmark = [pytest.mark.asyncio, pytest.mark.no_test_doubles, pytest.mark.no_service_client_patch]


async def test_sync_app_exposes_i18n_ru(sync_app: FastAPI) -> None:
    async with AsyncClient(transport=ASGITransport(app=sync_app), base_url="http://testserver") as client:
        response = await client.get("/api/i18n/ru")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "private, max-age=60, must-revalidate"
    payload = parse_json_object(response.content)
    assert "landing" in payload
    platform = require_json_object(payload["platform"])
    assert require_json_object(platform["menu"])["logout"]
    billing = require_json_object(payload["billing"])
    detail = require_json_object(billing["notifications"])["balance_blocked_api_detail"]
    assert isinstance(detail, str) and len(detail) > 0


async def test_sync_app_rejects_unknown_locale(sync_app: FastAPI) -> None:
    async with AsyncClient(transport=ASGITransport(app=sync_app), base_url="http://testserver") as client:
        response = await client.get("/api/i18n/de")
    assert response.status_code == 400 and "max-age" not in response.headers.get("cache-control", "")


async def test_translation_files_change_between_requests(tmp_path: Path) -> None:
    app = FastAPI()
    register_platform_i18n_routes(app, tmp_path)
    root = tmp_path / "core/i18n/translations"
    for language in ("ru", "en"):
        folder = root / language
        folder.mkdir(parents=True)
        _ = (folder / "_private.json").write_text('{"hidden":true}')
        _ = (folder / "ui.json").write_text('{"locale":"' + language + '"}')

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        async def read(language: str) -> bytes:
            response = await client.get("/api/i18n/" + language)
            assert response.status_code == 200 and response.headers["content-type"] == "application/json"
            return response.content

        initial = await read("ru")
        assert parse_json_object(initial) == {"ui": {"locale": "ru"}}
        assert parse_json_object(await read("en")) == {"ui": {"locale": "en"}}
        assert await read("ru") == initial
        replacement = root / "ru/new.tmp"
        _ = replacement.write_text('{"locale":"RU"}')
        _ = replacement.replace(root / "ru/ui.json")
        assert parse_json_object(await read("ru")) == {"ui": {"locale": "RU"}}
        extra = root / "ru/chat.json"
        _ = extra.write_text('{"title":"Диалог"}')
        assert parse_json_object(await read("ru")) == {"ui": {"locale": "RU"}, "chat": {"title": "Диалог"}}
        extra.unlink()
        assert parse_json_object(await read("ru")) == {"ui": {"locale": "RU"}}
        assert parse_json_object(await read("en")) == {"ui": {"locale": "en"}}
