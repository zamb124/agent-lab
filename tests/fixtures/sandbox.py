"""Клиент реального процесса Sandbox из тестового стека."""

import pytest

from apps.flows.di import FlowsDi
from core.clients.sandbox_client import SandboxClient


@pytest.fixture
def sandbox_client(di: FlowsDi, sandbox_services: dict[str, str]) -> SandboxClient:
    return di.sandbox_client
