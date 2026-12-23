import asyncio
import os
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

from openai import AsyncOpenAI, DefaultAsyncHttpx2Client

from core.types import JsonObject, parse_json_value, require_json_array, require_json_object
from tests.fixtures.process import spawn_tool
from tests.fixtures.test_database_env import TEST_ROUTER_CONTROL_TOKEN, TEST_ROUTER_INFERENCE_TOKEN

Router = tuple[str, list[str], list[JsonObject]]


def sdk(url: str, key: str) -> AsyncOpenAI:
    return AsyncOpenAI(
        api_key=key,
        base_url=url,
        max_retries=0,
        http_client=DefaultAsyncHttpx2Client(trust_env=False),
    )


async def node_catalog(url: str, key: str) -> list[JsonObject]:
    """Execute the public console example with the pinned SDK. Never put a key in argv or test logs."""
    examples = require_json_array(parse_json_value(Path("core/ai/router_quickstart.json").read_bytes()))
    example, = [row for row in map(require_json_object, examples) if row["language"] == "javascript"]
    program = "\n".join(str(line) for line in require_json_array(example["code"]))
    process = await spawn_tool(
        "node", "--input-type=module", "-", stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        env={"PATH": os.environ["PATH"], "ROUTER_BASE_URL": url, "ROUTER_API_KEY": key},
    )
    try:
        async with asyncio.timeout(15):
            output, _ = await process.communicate(program.encode())
    finally:
        if process.returncode is None:
            process.kill()
            _ = await process.wait()
    if process.returncode:
        raise RuntimeError(f"Node.js catalog example failed (exit {process.returncode})")
    return [require_json_object(row) for row in require_json_array(parse_json_value(output))]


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
            **({"ROUTER_INFERENCE_URL": replica, "ROUTER_INFERENCE_TOKEN": TEST_ROUTER_INFERENCE_TOKEN} if replica else {}),
            "ROUTER_LISTEN": "127.0.0.1:0",
            "ROUTER_CONTROL_URL": url,
            "ROUTER_CONTROL_TOKEN": TEST_ROUTER_CONTROL_TOKEN,
        },
    )
    try:
        address = await _router_address(process)
        yield f"http://{address}/v1", process
    finally:
        if process.returncode is None:
            process.terminate()
        _ = await asyncio.wait_for(process.wait(), timeout=10)
