"""Port collisions depend on the actual test service bind address."""

import os
import socket
import subprocess
import sys
import time

import psutil
import pytest

from scripts.dev.sandbox_cargo import SANDBOX_BINARY
from scripts.testing.process_preflight_cleanup import (
    ProcessCatalog,
    busy_ports_for_catalog,
    collect_candidates,
    conflicts_with_http_bind,
    owns_sandbox,
    stack_sessions,
)
from scripts.testing.processes import is_live


def test_exited_child_waiting_for_reap_does_not_hold_stack() -> None:
    with subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE) as child:
        process = psutil.Process(child.pid)
        assert is_live(process)
        assert is_live(child.pid)
        assert child.stdin is not None
        _ = child.stdin.write(b"done\n")
        child.stdin.flush()
        deadline = time.monotonic() + 5
        while is_live(process) and time.monotonic() < deadline:
            time.sleep(0.01)
        assert not is_live(process)
        assert not is_live(child.pid)
        assert child.wait(timeout=2) == 0


@pytest.mark.parametrize("address", ["0.0.0.0", "::", "127.0.0.1", "::ffff:127.0.0.1"])
def test_local_listener_blocks_stack_reset(address: str) -> None:
    assert conflicts_with_http_bind(address)


@pytest.mark.parametrize("address", ["192.0.2.1", "fd84:c29d:5301::2", "::1"])
def test_unrelated_interface_does_not_block_preflight(address: str) -> None:
    assert not conflicts_with_http_bind(address)


@pytest.mark.parametrize("address", ["127.0.0.1", "0.0.0.0"])
def test_preflight_checks_real_listener_without_disturbing_it(address: str) -> None:
    with socket.socket() as server:
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((address, 0))
        port = server.getsockname()[1]
        server.listen()
        catalog = ProcessCatalog(ports={port}, granian=(), taskiq=())
        assert busy_ports_for_catalog(catalog) == {port}
        server.settimeout(2)
        connection = server.accept()[0]
        with connection:
            connection.settimeout(2)
            assert connection.recv(1) == b""
    assert busy_ports_for_catalog(catalog) == set()


def test_only_the_test_sandbox_from_this_checkout_can_be_reaped() -> None:
    env = {"TESTING": "true", "SERVER__HOST": "127.0.0.1", "SERVER__PORT": "9029"}
    command = [str(SANDBOX_BINARY), "serve"]
    assert owns_sandbox(command, env, 9029)
    assert not owns_sandbox(command, {}, 9029)
    assert not owns_sandbox(command, env | {"TESTING": "false"}, 9029)
    assert not owns_sandbox(command, env | {"SERVER__HOST": "0.0.0.0"}, 9029)
    assert not owns_sandbox(command, env, 9030)
    assert not owns_sandbox(["/other/sandbox", "serve"], env, 9029)
    assert not owns_sandbox([str(SANDBOX_BINARY), "check"], env, 9029)

def test_only_matching_service_sessions_are_cleanup_candidates() -> None:
    """An independent command mentioning a test service is not that service."""
    catalog = ProcessCatalog(ports=set(), granian=("example.test:app",), taskiq=())
    with subprocess.Popen(
        [sys.executable, "-c", "input()", "granian", *catalog.granian],
        stdin=subprocess.PIPE, start_new_session=True, env={**os.environ, "TESTING": "true"},
    ) as child:
        try:
            sessions = stack_sessions()
            assert os.getsid(0) not in sessions
            assert child.pid in sessions[child.pid]
            assert child.pid not in collect_candidates(catalog)
        finally:
            _ = child.communicate(b"done\n", timeout=5)
