"""DI sandbox capability из lifespan приложения."""

from __future__ import annotations

import pytest_asyncio
from fastapi import FastAPI

from apps.sandbox.capability.di import SandboxCapabilityDi
from core.di import require_di
from tests.fixtures.service_processes import ServiceProcesses


@pytest_asyncio.fixture
async def sandbox_capability_app(service_processes: ServiceProcesses) -> FastAPI:
    return await service_processes.app("sandbox_capability")


@pytest_asyncio.fixture
async def sandbox_capability_di(sandbox_capability_app: FastAPI) -> SandboxCapabilityDi:
    return require_di(sandbox_capability_app, SandboxCapabilityDi)
