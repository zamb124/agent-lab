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
for name, expected in (("rag", 39002), ("networkle", 39003), ("sandbox", 39029)):
    key = f"SERVER__{name.upper()}_SERVICE_URL"
    assert ports[name] == expected
    assert COMMON_TEST_ENV[key] == TEST_DATABASE_ENV[key]
    assert COMMON_TEST_ENV[key].endswith(f":{expected}")
    if name != "sandbox":
        assert SERVICE_UI_REGISTRY[name].port == expected
""",
        ],
        env=dict(os.environ, TEST_RAG_PORT="39002", TEST_NETWORKLE_PORT="39003", TEST_SANDBOX_PORT="39029"),
        check=True,
    )


@pytest.mark.parametrize("port", ["0", "65536", "39003"])
def test_invalid_service_ports_rejected(port: str) -> None:
    result = subprocess.run(
        [sys.executable, "-c", "import tests.fixtures.test_database_env"],
        env=dict(os.environ, TEST_RAG_PORT=port, TEST_NETWORKLE_PORT="39003", TEST_SANDBOX_PORT="39029"),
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


def test_parallel_browser_servers_receive_distinct_ports() -> None:
    from scripts.testing.ports import local_ports

    ports = local_ports(2)
    assert len(set(ports)) == 2
    assert all(0 < port < 65536 for port in ports)
    with pytest.raises(ValueError):
        _ = local_ports(0)


def test_only_the_ready_stack_can_supply_clients() -> None:
    from scripts.testing.resources import Startup
    from scripts.testing.stack import StackManifest, StackProcess
    from tests.fixtures.services import LiveStack

    pid = os.getpid()
    http = StackProcess("flows", "granian", pid, 39100, None, "", "")
    worker = StackProcess("flows_worker", "taskiq", pid, None, "flows", "", "")
    manifest = StackManifest(controller_pid=pid, processes=[http, worker], external={})
    for status in ("starting", "failed"):
        with pytest.raises(RuntimeError, match="not ready"):
            _ = LiveStack(manifest, Startup(pid=pid, status=status))
    with pytest.raises(RuntimeError, match="replaced"):
        _ = LiveStack(manifest, Startup(pid=pid + 1, status="ready"))

    stack = LiveStack(manifest, Startup(pid=pid, status="ready"))
    assert stack.http("flows") == "http://127.0.0.1:39100"
    stack.worker("flows_worker")
    with pytest.raises(ValueError, match="not a TaskIQ"):
        stack.worker("flows")
    with pytest.raises(ValueError, match="not an HTTP"):
        _ = stack.http("flows_worker")
    with pytest.raises(RuntimeError, match="centrifugo"):
        _ = stack.http("centrifugo")
    with pytest.raises(RuntimeError, match="missing"):
        _ = stack.http("missing")
    manifest.processes.append(http)
    with pytest.raises(RuntimeError, match="one running"):
        _ = stack.http("flows")


def test_readiness_does_not_mask_process_exit() -> None:
    from scripts.testing.resources import Startup
    from scripts.testing.stack import StackManifest, StackProcess
    from tests.fixtures.services import LiveStack

    pid = os.getpid()
    with subprocess.Popen([sys.executable, "-c", "import sys; sys.stdin.read()"], stdin=subprocess.PIPE) as child:
        worker = StackProcess("worker", "taskiq", child.pid, None, "queue", "", "")
        stack = LiveStack(
            StackManifest(controller_pid=pid, processes=[worker], external={}), Startup(pid=pid, status="ready"),
        )
        stack.worker("worker")
        _ = child.communicate(timeout=5)
        with pytest.raises(RuntimeError, match="one running"):
            stack.worker("worker")
