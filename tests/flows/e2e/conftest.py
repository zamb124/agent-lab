"""Общие фикстуры flows e2e.

E2E-тесты исполняют flow с code-нодами и tools через RemoteSandboxRunner ->
sandbox. Без sandbox-контура тесты падают с ConnectError
при изолированном запуске. Autouse-зависимость на session-scoped sandbox_services
делает контур детерминированно поднятым для всего пакета.
"""

from __future__ import annotations

import pytest

from apps.sandbox.guest.services.slots import require_docker
from core.config import get_settings


@pytest.fixture(autouse=True)
def _ensure_sandbox_contour_e2e(sandbox_services: dict[str, str]) -> None:
    _ = sandbox_services


@pytest.fixture
async def docker_farm() -> None:
    """При выбранном Docker его доступность обязательна для всего профиля."""
    if get_settings().sandbox_guest.executor != "docker":
        pytest.skip("sandbox guest executor is not docker")
    await require_docker()
