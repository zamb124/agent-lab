"""Bound the Engine handshake even when Docker Desktop leaves a dead socket behind."""

import re
import subprocess
import sys
from pathlib import Path

PROBE_SECONDS = 10
COMPOSE_SECONDS = 600


def require_docker() -> str:
    try:
        result = subprocess.run(
            ["docker", "version", "--format", "{{.Server.Version}}"],
            capture_output=True, text=True, timeout=PROBE_SECONDS, check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"Docker Engine не ответил за {PROBE_SECONDS} с. Проверьте docker version.") from error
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
        r"|Docker Compose timeout \(\d+s\)|Docker Engine не ответил[^\n]{0,80}",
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
