"""Фикстуры сервиса stock (shared; не импортировать tests.stock.conftest как pytest_plugins).

Тесты идут по продовому пути: реальный Postgres (platform_stock), настоящий
AuthMiddleware, настоящий OpenFGA (`ensure_warehouse_defaults` пишет tuples).
Подмен и заглушек здесь нет.

HTTP: `stock_client` (владелец в `system`), `stock_client_company2` (чужая компания).
Домен: `stock_di`, `stock_init` (компания `system` инициализирована).
"""

from __future__ import annotations

from collections.abc import AsyncIterator

import pytest_asyncio
from fastapi import FastAPI
from httpx2 import AsyncClient

from apps.stock.di import StockDi
from core.di import require_di
from tests.fixtures.clients import asgi_client
from tests.fixtures.service_processes import ServiceProcesses

API_PREFIX = "/stock/api/v1"


@pytest_asyncio.fixture(scope="session")
async def stock_app(service_processes: ServiceProcesses, setup_database_before_tests: None) -> FastAPI:
    _ = setup_database_before_tests
    return await service_processes.app("stock")


@pytest_asyncio.fixture(scope="session")
async def stock_di(stock_app: FastAPI) -> StockDi:
    return require_di(stock_app, StockDi)


@pytest_asyncio.fixture
async def stock_init(stock_di) -> StockDi:
    """`init_company_stock` для `system` — виртуальные локации и базовые ЕИ."""
    await stock_di.company_init_service.init_company_stock(company_id="system")
    return stock_di


@pytest_asyncio.fixture
async def stock_client(
    stock_app, stock_di, auth_headers_system
) -> AsyncIterator[AsyncClient]:
    """HTTP клиент для Stock API (ASGI transport, владелец system)."""
    _ = stock_di
    async with asgi_client(stock_app, auth_headers_system) as client:
        yield client


@pytest_asyncio.fixture
async def stock_client_company2(
    stock_app, stock_di, auth_headers_company2
) -> AsyncIterator[AsyncClient]:
    """Пользователь другой компании: данные `system` ему недоступны."""
    _ = stock_di
    async with asgi_client(stock_app, auth_headers_company2) as client:
        yield client
