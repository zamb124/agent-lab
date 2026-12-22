"""Дополнительная сессия Secrets в независимой компании."""

from collections.abc import AsyncIterator

import pytest_asyncio
from fastapi import FastAPI
from httpx2 import AsyncClient

from tests.fixtures.clients import asgi_client


@pytest_asyncio.fixture
async def secrets_client_company2(
    secrets_app: FastAPI,
    setup_database_before_tests: None,
    auth_headers_company2: dict[str, str],
) -> AsyncIterator[AsyncClient]:
    _ = setup_database_before_tests
    async with asgi_client(secrets_app, auth_headers_company2) as client:
        yield client
