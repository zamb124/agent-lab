"""DI единственного приложения Sandbox."""

from __future__ import annotations

import os

import pytest_asyncio
from fastapi import FastAPI

from apps.sandbox.di import SandboxDi
from core.di import require_di
from scripts.testing.sandbox_kata import local_sandbox_env
from tests.fixtures.service_processes import ServiceProcesses


@pytest_asyncio.fixture
async def sandbox_app(service_processes: ServiceProcesses) -> FastAPI:
    # The in-process service needs the same SDK directories and worker as test-up.
    if "SANDBOX_EXEC__WORKER_COMMAND" not in os.environ:
        os.environ.update(local_sandbox_env(testing=True))
    return await service_processes.app("sandbox")


@pytest_asyncio.fixture
async def sandbox_di(sandbox_app: FastAPI) -> SandboxDi:
    return require_di(sandbox_app, SandboxDi)
