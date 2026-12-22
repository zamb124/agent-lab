"""NETWORKLE-специфичные фикстуры.

DI: `networkle_di` (корневой conftest) — `NetworkleDi` приложения networkle; `networkle_worker_di` — DI процесса networkle_worker.
"""

from __future__ import annotations

import pytest
import pytest_asyncio

from apps.networkle.di import NetworkleDi
from core.test_scope import TEST_SCOPE_HEADER
from tests.fixtures.require_openfga import require_openfga as require_openfga
from tests.fixtures.service_processes import ServiceProcesses


@pytest_asyncio.fixture
async def networkle_worker_di(service_processes: ServiceProcesses) -> NetworkleDi:
    """DI процесса networkle_worker: анализ заметок, импорт знаний, интеграции."""
    return await service_processes.di(NetworkleDi)


@pytest.fixture
def networkle_model_headers(auth_headers_system: dict[str, str], platform_test_scope: str) -> dict[str, str]:
    return {**auth_headers_system, TEST_SCOPE_HEADER: platform_test_scope}
