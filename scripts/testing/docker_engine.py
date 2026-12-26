"""Bound the Engine handshake even when Docker Desktop leaves a dead socket behind."""

import os
import re
import socket
import subprocess
import sys
from pathlib import Path

PROBE_SECONDS = 10
COMPOSE_SECONDS = 600


def desktop_priority() -> int | None:
    """Query just the local socket owner. A system-wide ps can stall during fork on macOS."""
    if sys.platform != "darwin" or os.environ.get("DOCKER_CONTEXT", "") not in ("", "desktop-linux"):
        return None
    address = os.environ.get("DOCKER_HOST") or f"unix://{Path.home()}/.docker/run/docker.sock"
    if not address.startswith("unix://"):
        return None
    try:
        with socket.socket(socket.AF_UNIX) as peer:
            peer.settimeout(0.5)
            peer.connect(address.removeprefix("unix://"))
            # Darwin sys/un.h: SOL_LOCAL, LOCAL_PEERPID.
            pid = peer.getsockopt(0, 2)
        if pid <= 1:
            return None
        result = subprocess.run(
            ["/bin/ps", "-p", str(pid), "-o", "pri=,comm="],
            capture_output=True, text=True, timeout=1, check=False,
        )
        priority, executable = result.stdout.strip().split(maxsplit=1)
        if result.returncode == 0 and Path(executable).name == "com.docker.backend":
            return int(priority)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return None


def desktop_warning(priority: int | None) -> str:
    if priority is None or priority > 4:
        return ""
    return (
        f"Docker Desktop · низкий приоритет macOS (PRI {priority}) · возможны таймауты Redis и БД. "
        "Проверьте игровой режим macOS и фоновые ограничения."
    )


def _version_probe(timeout: int) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", "version", "--format", "{{.Server.Version}}"],
        capture_output=True, text=True, timeout=timeout, check=False,
    )


def engine_failure() -> str:
    """Single read-only diagnostic after losing a stack process. Never delay cleanup for a retry."""
    try:
        result = _version_probe(2)
    except subprocess.TimeoutExpired:
        return "Docker Engine не ответил за 2 с"
    except OSError:
        return "не удалось запустить Docker CLI"
    if result.returncode or result.stdout.strip() in ("", "<no value>"):
        return "Docker Engine недоступен"
    return ""


def require_docker() -> str:
    try:
        try:
            result = _version_probe(PROBE_SECONDS)
        except subprocess.TimeoutExpired:
            # Docker Desktop may still be waking up. Only repeat the read-only probe.
            result = _version_probe(PROBE_SECONDS)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"Docker Engine не ответил за {2 * PROBE_SECONDS} с. Проверьте docker version.") from error
    except OSError as error:
        raise RuntimeError(f"Не удалось запустить Docker CLI: {error}") from error
    version = result.stdout.strip()
    if result.returncode or not version or version == "<no value>":
        detail = result.stderr.strip() or "нет версии сервера"
        raise RuntimeError(f"Docker Engine недоступен. Проверьте docker version. {detail[-500:]}")
    return version


def stack_failure(log: Path) -> str:
    """Keep the useful Compose diagnostic without copying arbitrary log data."""
    with log.open("rb") as stream:
        size = stream.seek(0, 2)
        _ = stream.seek(max(0, size - 32768))
        tail = stream.read().decode(errors="replace")
    matches = re.findall(
        r"container [\w.-]+ (?:exited \(\d+\)|is unhealthy|is not running)"
        + r"|Docker Compose timeout \(\d+s\)|Docker Engine не ответил[^\n]{0,80}",
        tail, re.IGNORECASE,
    )
    return matches[-1] if matches else ""


def compose(args: list[str]) -> int:
    # Compose --wait-timeout only covers readiness. A dead daemon can block
    # earlier, during project discovery, image pulls or container creation.
    try:
        return subprocess.run(["docker-compose", *args], check=False, timeout=COMPOSE_SECONDS).returncode
    except subprocess.TimeoutExpired:
        print(f"Docker Compose timeout ({COMPOSE_SECONDS}s)", file=sys.stderr)
        return 124


if __name__ == "__main__":
    raise SystemExit(compose(sys.argv[1:]))
