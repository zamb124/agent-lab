"""Очистка процессов тестового стека по каталогу сервисов и дереву дочерних процессов."""

from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import psutil

REPO_ROOT = Path(__file__).resolve().parents[2]
TEST_HTTP_HOST = "127.0.0.1"


def _conflicts_with_http_bind(address: str) -> bool:
    # Granian binds the IPv4 loopback only. Wildcards can cover it too,
    # including a dual-stack IPv6 socket, unlike a specific external address.
    return address in {TEST_HTTP_HOST, "0.0.0.0", "::", f"::ffff:{TEST_HTTP_HOST}"}


@dataclass(frozen=True)
class ProcessCatalog:
    ports: set[int]
    granian: tuple[str, ...]
    taskiq: tuple[str, ...]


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


def _listening_test_ports_by_pid(catalog: ProcessCatalog) -> dict[int, set[int]]:
    by_pid: dict[int, set[int]] = {}
    for process in psutil.process_iter(["pid"]):
        try:
            connections = process.net_connections(kind="inet")
        except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess):
            continue
        for conn in connections:
            if conn.status != psutil.CONN_LISTEN:
                continue
            if conn.laddr and conn.laddr.port in catalog.ports and _conflicts_with_http_bind(conn.laddr.ip):
                by_pid.setdefault(process.pid, set()).add(conn.laddr.port)
    return by_pid


# Порт-форварды docker compose (Centrifugo :19000, Postgres, Redis, SeaweedFS) держит Docker Desktop:
# его процессы — не stale-тест, их убийство валит весь compose-стек.
_DOCKER_COMMAND_MARKERS: tuple[str, ...] = ("Docker.app", "com.docker.", "docker-proxy")


def _candidate_reason(process: psutil.Process, catalog: ProcessCatalog) -> str | None:
    command = _command(process)
    if not command:
        return None
    if any(marker in command for marker in _DOCKER_COMMAND_MARKERS):
        return None
    if not _cwd_is_repo(process):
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

    gone, alive = psutil.wait_procs(processes, timeout=grace_seconds)
    for process in alive:
        try:
            process.kill()
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    killed_alive, still_alive = psutil.wait_procs(alive, timeout=2.0)
    return len(gone) + len(killed_alive), len(still_alive)


def _ports_still_listening(catalog: ProcessCatalog) -> dict[int, set[int]]:
    by_pid = _listening_test_ports_by_pid(catalog)
    busy: dict[int, set[int]] = {}
    for pid, ports in by_pid.items():
        if pid in _protected_pids():
            continue
        busy[pid] = ports
    return busy


def cleanup(catalog: ProcessCatalog, *, dry_run: bool, grace_seconds: float = 3.0) -> int:
    candidates = _collect_candidates(catalog)
    if not dry_run:
        # A port is evidence of a conflict, never of ownership. Do not reset
        # shared databases while another checkout is running.
        conflicts = set(_ports_still_listening(catalog)).difference(candidates)
        if conflicts:
            print(f"test_process_preflight_cleanup: порты заняты сторонними процессами {sorted(conflicts)}", file=sys.stderr)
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
    busy_ports = _ports_still_listening(catalog)
    print(
        f"test_process_preflight_cleanup: killed={killed}, alive={alive}"
    )
    if busy_ports:
        print("test_process_preflight_cleanup: тестовые HTTP-порты всё ещё заняты:", file=sys.stderr)
        for pid, ports in sorted(busy_ports.items()):
            try:
                command = _command(psutil.Process(pid))
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                command = ""
            short_command = command[:220]
            port_list = ",".join(str(port) for port in sorted(ports))
            print(
                f"  pid={pid} ports={port_list} cmd={short_command!r}",
                file=sys.stderr,
            )
        return 1
    if alive:
        return 1
    return 0
