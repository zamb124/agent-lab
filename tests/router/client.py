import asyncio
import sys
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from openai import AsyncOpenAI, DefaultAsyncHttpx2Client

from core.types import JsonObject

SERVICE_TOKEN = "test-only-router-control-service-token"
Router = tuple[str, list[str], list[JsonObject]]


def sdk(url: str, key: str) -> AsyncOpenAI:
    return AsyncOpenAI(
        api_key=key,
        base_url=url,
        max_retries=0,
        http_client=DefaultAsyncHttpx2Client(trust_env=False),
    )


async def _router_address(process: asyncio.subprocess.Process) -> str:
    stderr = process.stderr
    assert stderr is not None
    prefix = b"Linnex AI Router listening on "
    async with asyncio.timeout(10):
        while line := await stderr.readline():
            if line.startswith(prefix):
                address = line.removeprefix(prefix).strip().decode("ascii")
                host, port = address.rsplit(":", 1)
                assert host == "127.0.0.1" and 0 < int(port) < 65536
                return address
        status = await process.wait()
        raise AssertionError(f"Router exited before announcing its listening address (status {status})")


@asynccontextmanager
async def running_router(binary: Path, url: str) -> AsyncGenerator[tuple[str, asyncio.subprocess.Process]]:
    process = await asyncio.create_subprocess_exec(
        str(binary.resolve()),
        # Use macOS posix_spawn, as in the SDK pilot. Avoid running the test
        # worker's gRPC fork handlers in the child before exec.
        close_fds=sys.platform != "darwin",
        stderr=asyncio.subprocess.PIPE,
        env={
            "ROUTER_LISTEN": "127.0.0.1:0",
            "ROUTER_CONTROL_URL": url,
            "ROUTER_CONTROL_TOKEN": SERVICE_TOKEN,
        },
    )
    try:
        address = await _router_address(process)
        yield f"http://{address}/v1", process
    finally:
        if process.returncode is None:
            process.terminate()
        _ = await asyncio.wait_for(process.wait(), timeout=10)
