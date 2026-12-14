"""DI единственного приложения Sandbox."""

from __future__ import annotations

import pytest_asyncio
from fastapi import FastAPI

from apps.sandbox.di import SandboxDi
from core.di import require_di
from tests.fixtures.service_processes import ServiceProcesses


@pytest_asyncio.fixture
async def sandbox_app(service_processes: ServiceProcesses) -> FastAPI:
    return await service_processes.app("sandbox")


@pytest_asyncio.fixture
async def sandbox_di(sandbox_app: FastAPI) -> SandboxDi:
    return require_di(sandbox_app, SandboxDi)
