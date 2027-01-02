"""Run a release image without external networking, against the same loopback tests.

The isolated namespace has only loopback. A disposable socket volume carries
one tunnel per explicitly allowed port to a second namespace on Docker Desktop.
Neither the volume nor the Docker socket is mounted in the Router container.
"""

import asyncio
import os
import re
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from uuid import uuid4

from tests.fixtures.process import spawn_tool

_NET = "agentlab-router-test-net:local"
_FLAGS = ("--pull=never", "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges")
# Only the outer bridge may use host.docker.internal. Loopback on the inner
# side preserves DSN, issuer, destination and publication checks byte for byte.
_INSIDE = """
for port in "$@"; do
  socat TCP4-LISTEN:$port,bind=127.0.0.1,reuseaddr,backlog=512,fork UNIX-CONNECT:/link/$port &
done
exec socat UNIX-LISTEN:/link/requests,backlog=512,fork TCP4:127.0.0.1:8030
"""
_OUTSIDE = """
for port in "$@"; do
  socat UNIX-LISTEN:/link/$port,backlog=512,fork TCP4:host.docker.internal:$port &
done
exec socat TCP4-LISTEN:8030,reuseaddr,backlog=512,fork UNIX-CONNECT:/link/requests
"""


# The process handles a Docker CLI in image mode. Kill the server itself, not the client.
_containers: dict[asyncio.subprocess.Process, str] = {}


async def kill_router(process: asyncio.subprocess.Process) -> None:
    name = _containers.get(process)
    if name:
        _ = await _docker("kill", "--signal=KILL", name)
    else:
        process.kill()
    assert await asyncio.wait_for(process.wait(), 10) == (137 if name else -9)


def selected_image(*, previous: bool = False) -> str | None:
    image = os.environ.get("TEST_ROUTER_LINUX_IMAGE")
    if previous and "TEST_ROUTER_PREVIOUS_LINUX_IMAGE" in os.environ:
        if not image:
            raise ValueError("A previous Router image requires a current Linux image")
        image = os.environ["TEST_ROUTER_PREVIOUS_LINUX_IMAGE"]
    if image is not None and not re.fullmatch("sha256:[0-9a-f]{64}", image):
        raise ValueError("Use immutable local image IDs for Router tests")
    return image


async def _docker(*args: str, cleanup: bool = False) -> str:
    process = await spawn_tool("docker", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=30)
    if process.returncode and not cleanup:
        raise RuntimeError(f"Docker {args[0]} failed: {stderr.decode()[:300]}")
    return stdout.decode().strip()


async def binary_digest(image: str) -> str:
    output = await _docker(
        "run", "--rm", *_FLAGS, "--platform=linux/amd64", "--network=none",
        "--entrypoint=sha256sum", image, "/usr/local/bin/linnex-router",
    )
    digest = output.split()[0]
    assert re.fullmatch("[0-9a-f]{64}", digest)
    return digest


@asynccontextmanager
async def isolated_router(
    image: str, ports: set[int], env: dict[str, str],
) -> AsyncGenerator[tuple[asyncio.subprocess.Process, int]]:
    assert "ROUTER_CONTROL_URL" not in env and "ROUTER_CONTROL_TOKEN" not in env
    assert ports and all(1024 <= p <= 65535 and p != 8030 for p in ports)
    name = "router-test-" + uuid4().hex
    inside, outside = name + "-local", name + "-host"
    links = tuple(str(port) for port in sorted(ports))
    flags = ("run", "-d", "--rm", *_FLAGS, "-v", name + ":/link")
    _ = await _docker("volume", "create", name)
    try:
        _ = await _docker(*flags, "--name", inside, "--network=none", _NET, "sh", "-ec", _INSIDE, "relay", *links)
        _ = await _docker(*flags, "--name", outside, "-p", "127.0.0.1::8030", _NET, "sh", "-ec", _OUTSIDE, "relay", *links)
        address = await _docker("port", outside, "8030/tcp")
        assert address.startswith("127.0.0.1:")
        port = int(address.split(":")[1])
        process = await spawn_tool(
            "docker", "run", "--rm", *_FLAGS, "--platform=linux/amd64",
            "--name", name, "--network=container:" + inside,
            *(flag for key in sorted(env) for flag in ("--env", key)), image,
            stderr=asyncio.subprocess.PIPE,
            env={
                **{name: os.environ[name] for name in ("PATH", "HOME", "DOCKER_HOST", "DOCKER_CONTEXT") if name in os.environ},
                **env, "ROUTER_LISTEN": "127.0.0.1:8030",
            },
        )
        _containers[process] = name
        try:
            yield process, port
        finally:
            del _containers[process]
            if process.returncode is None:
                process.terminate()
            _ = await asyncio.wait_for(process.wait(), timeout=10)
    finally:
        _ = await _docker("rm", "-f", name, inside, outside, cleanup=True)
        _ = await _docker("volume", "rm", name)
