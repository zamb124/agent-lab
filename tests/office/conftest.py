"""
Office-специфичные фикстуры.

OpenFGA обязателен для Office PDP (нет SQL fallback).
"""

from collections.abc import AsyncIterator

import pytest_asyncio
from fastapi import FastAPI

from apps.office.di import OfficeDi
from core.di import require_di
from tests.fixtures.require_openfga import require_openfga as require_openfga


@pytest_asyncio.fixture
async def office_di(office_app: FastAPI) -> AsyncIterator[OfficeDi]:
    """Тот же ``OfficeDi``, что собирает lifespan ``office_app``."""
    yield require_di(office_app, OfficeDi)
