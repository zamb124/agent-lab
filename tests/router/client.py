import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from openai import AsyncOpenAI, DefaultAsyncHttpx2Client

from core.types import JsonObject
from tests.fixtures.process import spawn_tool

REPLICA_TOKEN = "test-only-router-inference-replica-token"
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
async def running_router(binary: Path, url: str, *, replica: str | None = None) -> AsyncGenerator[tuple[str, asyncio.subprocess.Process]]:
    process = await spawn_tool(
        str(binary.resolve()),
        stderr=asyncio.subprocess.PIPE,
        env={
            **({"ROUTER_INFERENCE_URL": replica, "ROUTER_INFERENCE_TOKEN": REPLICA_TOKEN} if replica else {}),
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
