"""Очистка процессов тестового стека по каталогу сервисов и дереву дочерних процессов."""

from __future__ import annotations

import ctypes
import errno
import os
import socket
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import psutil

from scripts.dev.run import ROUTER_EXECUTABLE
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
    router_port: int | None = None


@dataclass(frozen=True)
class Candidate:
    process: psutil.Process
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


def _darwin_pids(list_pids: Callable[[int, int, ctypes.Array[ctypes.c_int], int], int]) -> list[int]:
    uid_only = 4  # PROC_UID_ONLY, <sys/proc_info.h>
    capacity = 1024
    while True:
        buf = (ctypes.c_int * capacity)()
        size = list_pids(uid_only, os.getuid(), buf, ctypes.sizeof(buf))
        if size <= 0:
            raise OSError(ctypes.get_errno(), "proc_listpids failed")
        if size < ctypes.sizeof(buf):
            break
        capacity *= 2
    return buf[:size // ctypes.sizeof(ctypes.c_int)]


def stack_sessions() -> dict[int, set[int]]:
    """_spawn starts an isolated session per service. Never inspect other workers' children."""
    if sys.platform == "darwin":
        # KERN_PROC_ALL (including psutil.pids) can stall on an unrelated child
        # between fork and exec. libproc lists our uid without reading argv.
        libproc = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
        pids = _darwin_pids(libproc.proc_listpids)
    else:
        pids = psutil.pids()
    sessions: dict[int, set[int]] = {}
    current = os.getsid(0)
    for pid in pids:
        if pid <= 1:
            continue
        try:
            leader = os.getsid(pid)
        except (PermissionError, ProcessLookupError):
            continue
        if leader != current:
            sessions.setdefault(leader, set()).add(pid)
    return sessions


def _protected_pids() -> set[int]:
    # Process.parents() also enumerates every PID on macOS.
    protected = {os.getpid()}
    pid = os.getppid()
    while pid > 1 and pid not in protected:
        protected.add(pid)
        try:
            pid = psutil.Process(pid).ppid()
        except psutil.Error:
            break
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


def owns_sandbox(command: list[str], env: dict[str, str], port: int) -> bool:
    """An interrupted startup may leave a Rust server without a stack manifest."""
    return (
        command == [str(SANDBOX_BINARY), "serve"]
        and env.get("TESTING") == "true"
        and env.get("SERVER__HOST") == TEST_HTTP_HOST
        and env.get("SERVER__PORT") == str(port)
    )


def _candidate_reason(process: psutil.Process, catalog: ProcessCatalog) -> str | None:
    if not _cwd_is_repo(process):
        return None
    try:
        command = process.cmdline()
        env = process.environ()
    except (psutil.Error, OSError):
        return None
    if env.get("TESTING") != "true":
        return None
    if catalog.sandbox_port is not None and owns_sandbox(command, env, catalog.sandbox_port):
        return "test-sandbox"
    if (
        catalog.router_port is not None and command == [str(ROUTER_EXECUTABLE)]
        and env.get("ROUTER_LISTEN") == f"{TEST_HTTP_HOST}:{catalog.router_port}"
    ):
        return "test-router"
    match command:
        case [_, "-m", "granian", "--interface", "asgi", app, "--host", host, "--port", port, *_]:
            if app in catalog.granian and host == TEST_HTTP_HOST and port in {str(p) for p in catalog.ports}:
                return f"test-granian:{app}"
        case [_, "-m", "taskiq", "worker" | "scheduler", target, *_] if target in catalog.taskiq:
            return f"test-taskiq:{target}"
        case _:
            return None
    return None


def collect_candidates(catalog: ProcessCatalog) -> dict[int, Candidate]:
    protected = _protected_pids()
    candidates: dict[int, Candidate] = {}

    for pid, members in stack_sessions().items():
        if pid not in members or members & protected:
            continue
        try:
            process = psutil.Process(pid)
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
        reason = _candidate_reason(process, catalog)
        if reason is None:
            continue
        candidates[pid] = Candidate(process, reason, _command(process))
        for child in members - {pid}:
            try:
                if os.getsid(child) == pid:
                    member = psutil.Process(child)
                    candidates[child] = Candidate(member, f"child-of:{pid}", _command(member))
            except (ProcessLookupError, PermissionError, psutil.NoSuchProcess, psutil.AccessDenied):
                continue
    return dict(sorted(candidates.items()))


def _terminate(candidates: dict[int, Candidate], *, grace_seconds: float) -> tuple[int, int]:
    # Keep the creation time captured during discovery so psutil can detect PID reuse.
    processes = [entry.process for entry in candidates.values()]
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
    candidates = collect_candidates(catalog)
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
        print(f"  pid={candidate.process.pid} reason={candidate.reason} cmd={short_command!r}")

    if dry_run:
        return 0

    killed, alive = _terminate(candidates, grace_seconds=grace_seconds)
    for _ in range(4):
        leftovers = collect_candidates(catalog)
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
