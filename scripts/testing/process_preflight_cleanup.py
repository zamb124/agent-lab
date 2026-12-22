"""Очистка процессов тестового стека по каталогу сервисов и дереву дочерних процессов."""

from __future__ import annotations

import errno
import os
import socket
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import psutil

from scripts.dev.sandbox_cargo import SANDBOX_BINARY
from scripts.testing.processes import is_live

REPO_ROOT = Path(__file__).resolve().parents[2]
TEST_HTTP_HOST = "127.0.0.1"


def conflicts_with_http_bind(address: str) -> bool:
    # Granian binds the IPv4 loopback only. Wildcards can cover it too,
    # including a dual-stack IPv6 socket, unlike a specific external address.
    return address in {TEST_HTTP_HOST, "0.0.0.0", "::", f"::ffff:{TEST_HTTP_HOST}"}


@dataclass(frozen=True)
class ProcessCatalog:
    ports: set[int]
    granian: tuple[str, ...]
    taskiq: tuple[str, ...]
    sandbox_port: int | None = None


@dataclass(frozen=True)
class Candidate:
    pid: int
    reason: str
    command: str


def _command(process: psutil.Process) -> str:
    try:
        cmdline = process.cmdline()
    except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess):
        return ""
    return " ".join(cmdline)


def _cwd_is_repo(process: psutil.Process) -> bool:
    try:
        cwd = Path(process.cwd()).resolve()
    except (OSError, psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess):
        return False
    try:
        return cwd == REPO_ROOT or REPO_ROOT in cwd.parents
    except RuntimeError:
        return False


def _protected_pids() -> set[int]:
    protected = {os.getpid(), os.getppid()}
    try:
        protected.update(parent.pid for parent in psutil.Process().parents())
    except (psutil.Error, OSError):
        pass
    return protected


def busy_ports_for_catalog(catalog: ProcessCatalog) -> set[int]:
    """Check the loopback listener, including wildcard and dual-stack bindings."""
    return {port for port in catalog.ports if _port_busy(port)}


def _port_busy(port: int) -> bool:
    # A dropped SYN on an overloaded host is inconclusive. Probe with a fresh socket.
    # Only an explicit refusal establishes that no service is listening.
    for _ in range(2):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.settimeout(0.2)
            status = probe.connect_ex((TEST_HTTP_HOST, port))
        if status not in {errno.EAGAIN, errno.EINPROGRESS, errno.ETIMEDOUT, errno.EINTR}:
            return status != errno.ECONNREFUSED
    return True


def _owned_ports(candidates: dict[int, Candidate]) -> set[int]:
    ports: set[int] = set()
    for pid in candidates:
        try:
            connections = psutil.Process(pid).net_connections(kind="inet")
        except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
        for conn in connections:
            if conn.status != psutil.CONN_LISTEN:
                continue
            if conn.laddr and conflicts_with_http_bind(conn.laddr.ip):
                ports.add(conn.laddr.port)
    return ports


# Порт-форварды docker compose (Centrifugo :19000, Postgres, Redis, SeaweedFS) держит Docker Desktop:
# его процессы — не stale-тест, их убийство валит весь compose-стек.
_DOCKER_COMMAND_MARKERS: tuple[str, ...] = ("Docker.app", "com.docker.", "docker-proxy")


def owns_sandbox(command: list[str], env: dict[str, str], port: int) -> bool:
    """An interrupted startup may leave a Rust server without a stack manifest."""
    return (
        command == [str(SANDBOX_BINARY), "serve"]
        and env.get("TESTING") == "true"
        and env.get("SERVER__HOST") == TEST_HTTP_HOST
        and env.get("SERVER__PORT") == str(port)
    )


def _candidate_reason(process: psutil.Process, catalog: ProcessCatalog) -> str | None:
    command = _command(process)
    if not command:
        return None
    if any(marker in command for marker in _DOCKER_COMMAND_MARKERS):
        return None
    if not _cwd_is_repo(process):
        return None

    if catalog.sandbox_port is not None and command == f"{SANDBOX_BINARY} serve":
        try:
            if owns_sandbox(process.cmdline(), process.environ(), catalog.sandbox_port):
                return "test-sandbox"
        except (psutil.Error, OSError):
            return None

    if "granian" in command:
        for app_path in catalog.granian:
            if app_path in command:
                return f"test-granian:{app_path}"

    if "taskiq" in command:
        for app_path in catalog.taskiq:
            if app_path in command:
                return f"test-taskiq:{app_path}"

    return None


def _collect_candidates(catalog: ProcessCatalog) -> dict[int, Candidate]:
    protected = _protected_pids()
    candidates: dict[int, Candidate] = {}

    for process in psutil.process_iter(["pid"]):
        pid = process.pid
        if pid in protected:
            continue
        reason = _candidate_reason(process, catalog)
        if reason is None:
            continue
        candidates[pid] = Candidate(pid=pid, reason=reason, command=_command(process))

    for pid in list(candidates):
        try:
            children = psutil.Process(pid).children(recursive=True)
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
            continue
        for child in children:
            if child.pid in protected or child.pid in candidates:
                continue
            candidates[child.pid] = Candidate(
                pid=child.pid,
                reason=f"child-of:{pid}",
                command=_command(child),
            )

    return dict(sorted(candidates.items()))


def _terminate(candidates: dict[int, Candidate], *, grace_seconds: float) -> tuple[int, int]:
    processes: list[psutil.Process] = []
    for pid in candidates:
        try:
            processes.append(psutil.Process(pid))
        except psutil.NoSuchProcess:
            continue

    for process in processes:
        try:
            process.terminate()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    _, alive = psutil.wait_procs(processes, timeout=grace_seconds)
    alive = [process for process in alive if is_live(process)]
    for process in alive:
        try:
            process.kill()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    _, still_alive = psutil.wait_procs(alive, timeout=2.0)
    live = sum(is_live(process) for process in still_alive)
    return len(processes) - live, live


def cleanup(catalog: ProcessCatalog, *, dry_run: bool, grace_seconds: float = 3.0) -> int:
    candidates = _collect_candidates(catalog)
    if not dry_run:
        # A port is evidence of a conflict, never of ownership. Do not reset
        # shared databases while another checkout is running.
        conflicts = busy_ports_for_catalog(catalog) - _owned_ports(candidates)
        if conflicts:
            print(f"test_process_preflight_cleanup: заняты HTTP-порты {sorted(conflicts)}", file=sys.stderr)
            return 1
    if not candidates:
        print("test_process_preflight_cleanup: процессов нет")
        return 0

    print(f"test_process_preflight_cleanup: найдено процессов={len(candidates)}")
    for candidate in candidates.values():
        short_command = candidate.command[:220]
        print(f"  pid={candidate.pid} reason={candidate.reason} cmd={short_command!r}")

    if dry_run:
        return 0

    killed, alive = _terminate(candidates, grace_seconds=grace_seconds)
    for _ in range(4):
        leftovers = _collect_candidates(catalog)
        if not leftovers:
            break
        round_killed, alive = _terminate(leftovers, grace_seconds=grace_seconds)
        killed += round_killed
    time.sleep(0.25)
    busy_ports = busy_ports_for_catalog(catalog)
    print(
        f"test_process_preflight_cleanup: killed={killed}, alive={alive}"
    )
    if busy_ports:
        print(f"test_process_preflight_cleanup: заняты HTTP-порты {sorted(busy_ports)}", file=sys.stderr)
        return 1
    if alive:
        return 1
    return 0
