"""Тихий probe авторизации для публичных страниц."""

import pytest
from httpx2 import AsyncClient

from core.types import parse_json_object


@pytest.mark.asyncio
async def test_auth_probe_anonymous_is_200_false(frontend_client: AsyncClient) -> None:
    response = await frontend_client.get("/frontend/api/auth/probe")

    assert response.status_code == 200
    assert parse_json_object(response.text, "auth probe body") == {"authenticated": False}


@pytest.mark.asyncio
async def test_auth_probe_with_session_is_200_true(frontend_client: AsyncClient, auth_token: str) -> None:
    frontend_client.cookies.set("auth_token", auth_token)
    response = await frontend_client.get("/frontend/api/auth/probe")

    assert response.status_code == 200
    assert parse_json_object(response.text, "auth probe body") == {"authenticated": True}
