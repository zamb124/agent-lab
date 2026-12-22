"""Clients for platform owners and anonymous search sessions."""

import pytest_asyncio
from httpx2 import ASGITransport, AsyncClient

from tests.fixtures.clients import asgi_client


@pytest_asyncio.fixture
async def frontend_client_system(frontend_app, auth_token_system):
    async with AsyncClient(
        transport=ASGITransport(app=frontend_app),
        base_url="http://testserver",
        cookies={"auth_token": auth_token_system},
        follow_redirects=True,
    ) as client:
        yield client


@pytest_asyncio.fixture
async def public_search_client(frontend_app, unique_id):
    """Анонимный клиент с уникальным client IP — свой redis-ключ квоты."""
    async with asgi_client(
        frontend_app, peer_id=unique_id, origin="http://testserver", follow_redirects=True,
    ) as client:
        yield client
