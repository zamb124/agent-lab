"""Интеграционные тесты Sync HTTP API (ASGI, Bearer, реальный sync worker)."""

from __future__ import annotations

import pytest
from httpx2 import AsyncClient

from core.types import parse_json_object
from tests.sync.api._helpers import seed_namespace_via_repo
from tests.sync.conftest import require_sync_di

pytestmark = [pytest.mark.asyncio, pytest.mark.usefixtures("sync_db_clean")]


async def test_http_list_namespaces_returns_default(
    sync_client: AsyncClient,
    sync_auth_headers: dict[str, str],
) -> None:
    """`GET /sync/api/v1/namespaces` возвращает namespace из shared.

    `NamespaceService.list` создаёт `default`, если его ещё нет, поэтому пустой
    список не ожидается.
    """
    r = await sync_client.get("/sync/api/v1/namespaces", headers=sync_auth_headers)
    assert r.status_code == 200
    items = parse_json_object(r.content)["items"]
    assert isinstance(items, list)
    assert any(isinstance(item, dict) and item["name"] == "default" for item in items)


async def test_http_put_namespace_sync_settings(
    sync_client: AsyncClient,
    sync_auth_headers: dict[str, str],
    company_id: str,
    unique_id: str,
) -> None:
    name = f"ns_{unique_id}_settings"
    _ = await seed_namespace_via_repo(require_sync_di(), company_id, name)
    r = await sync_client.put(
        f"/sync/api/v1/namespaces/{name}",
        headers=sync_auth_headers,
        json={
            "sync_settings": {
                "transcribe_voice_messages": True,
                "speech_to_chat_enabled": False,
            }
        },
    )
    assert r.status_code == 200, r.text
    body = parse_json_object(r.content)
    assert body["name"] == name
    settings = body["sync_settings"]
    assert isinstance(settings, dict)
    assert settings["transcribe_voice_messages"] is True
    assert settings["speech_to_chat_enabled"] is False


async def test_http_put_namespace_not_found(
    sync_client: AsyncClient,
    sync_auth_headers: dict[str, str],
    unique_id: str,
) -> None:
    r = await sync_client.put(
        f"/sync/api/v1/namespaces/missing_{unique_id}",
        headers=sync_auth_headers,
        json={"sync_settings": None},
    )
    assert r.status_code == 404


async def test_topic_without_namespace_is_rejected(
    sync_client: AsyncClient,
    sync_auth_headers: dict[str, str],
) -> None:
    response = await sync_client.post(
        "/sync/api/v1/channels/",
        headers=sync_auth_headers,
        json={"type": "topic", "name": "Missing namespace"},
    )
    assert response.status_code == 422, response.text
    assert "topic requires namespace" in response.text


async def test_http_list_channels_empty(
    sync_client: AsyncClient,
    sync_auth_headers: dict[str, str],
) -> None:
    r = await sync_client.get("/sync/api/v1/channels/", headers=sync_auth_headers)
    assert r.status_code == 200
    assert parse_json_object(r.content)["items"] == []
