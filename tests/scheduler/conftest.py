"""Reuse the test process application and its existing scheduler DI."""

import pytest_asyncio

from apps.scheduler.di import SchedulerDi
from core.di import require_di
from tests.fixtures.service_processes import ServiceProcesses


@pytest_asyncio.fixture(scope="session")
async def scheduler_di(service_processes: ServiceProcesses, setup_database_before_tests: None) -> SchedulerDi:
    _ = setup_database_before_tests
    return require_di(await service_processes.app("scheduler"), SchedulerDi)
