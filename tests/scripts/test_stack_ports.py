"""A port override must reach the launcher, HTTP clients and browser tests together."""

import os
import subprocess
import sys

import pytest


def test_stack_port_overrides() -> None:
    _ = subprocess.run(
        [
            sys.executable,
            "-c",
            """
from scripts.testing.stack import COMMON_TEST_ENV, build_granian_services
from tests.ui.apps import SERVICE_UI_REGISTRY
from tests.fixtures.test_database_env import TEST_DATABASE_ENV

ports = {service.name: service.port for service in build_granian_services(1)}
for name, expected in (("rag", 39002), ("crm", 39003), ("sandbox", 39029)):
    key = f"SERVER__{name.upper()}_SERVICE_URL"
    assert ports[name] == expected
    assert COMMON_TEST_ENV[key] == TEST_DATABASE_ENV[key]
    assert COMMON_TEST_ENV[key].endswith(f":{expected}")
    if name != "sandbox":
        assert SERVICE_UI_REGISTRY[name].port == expected
""",
        ],
        env=dict(os.environ, TEST_RAG_PORT="39002", TEST_CRM_PORT="39003", TEST_SANDBOX_PORT="39029"),
        check=True,
    )


@pytest.mark.parametrize("port", ["0", "65536", "39003"])
def test_invalid_service_ports_rejected(port: str) -> None:
    result = subprocess.run(
        [sys.executable, "-c", "import tests.fixtures.test_database_env"],
        env=dict(os.environ, TEST_RAG_PORT=port, TEST_CRM_PORT="39003", TEST_SANDBOX_PORT="39029"),
        text=True,
        capture_output=True,
        check=False,
    )
    assert result.returncode != 0
    assert "ValueError: TEST_RAG_PORT" in result.stderr


def test_preflight_refuses_running_controller() -> None:
    # 'preflight' only checks readiness. Never invoke a destructive cleanup from a test.
    result = subprocess.run(
        [sys.executable, "-m", "scripts.testing.stack", "preflight"],
        env=dict(os.environ, WORKERS="1"),
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "Тестовый стек занят" in result.stderr
