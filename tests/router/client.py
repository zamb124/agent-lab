import asyncio
import os
from base64 import urlsafe_b64encode
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path
from secrets import token_bytes
from urllib.parse import urlsplit

from openai import AsyncOpenAI, DefaultAsyncHttpx2Client
from pydantic import SecretStr

from core.ai.router_publication import RoutePublisher
from core.secrets.signing import derive_execution_token_keypair_from_secret
from core.types import JsonObject, parse_json_value, require_json_array, require_json_object
from tests.fixtures.process import spawn_tool
from tests.fixtures.test_database_env import (
    TEST_ROUTER_CONTROL_TOKEN,
    TEST_ROUTER_INFERENCE_TOKEN,
    TEST_ROUTER_SIGNING_ENV,
    router_identity_env,
)

Router = tuple[str, list[str], list[JsonObject]]
_RECEIPT_KEY, _RECEIPT_PUBLIC = derive_execution_token_keypair_from_secret("test-only-router-receipts")
_NEXT_KEY, _ = derive_execution_token_keypair_from_secret("test-only-next-router-receipts")


def published_identity(release: str) -> tuple[dict[str, str], RoutePublisher]:
    secret = urlsafe_b64encode(token_bytes(32)).decode()
    env = {
        **router_identity_env(), "ROUTER_CATALOG_REVISION": release, "ROUTER_PUBLICATION_KEY": secret,
        "ROUTER_INTENT_PUBLIC_KEY": TEST_ROUTER_SIGNING_ENV["ROUTER_INTENT_PUBLIC_KEY"],
    }
    return env, RoutePublisher(SecretStr(secret))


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


async def _router_address(process: asyncio.subprocess.Process, expected_error: str | None) -> str:
    stderr = process.stderr
    assert stderr is not None
    prefix = b"Linnex AI Router listening on "
    async with asyncio.timeout(10):
        while line := await stderr.readline():
            if expected_error and expected_error.encode() in line:
                assert await process.wait() != 0
                raise RuntimeError(expected_error)
            if line.startswith(prefix):
                address = line.removeprefix(prefix).strip().decode("ascii")
                host, port = address.rsplit(":", 1)
                assert host == "127.0.0.1" and 0 < int(port) < 65536
                return address
        status = await process.wait()
        raise AssertionError(f"Router exited before announcing its listening address (status {status})")


@asynccontextmanager
async def running_router(
    binary: Path, url: str | None, *, replica: str | None = None, receipt_dsn: str | None = None,
    expected_error: str | None = None,
    rotated: bool = False, identity: dict[str, str] | None = None, isolate_to: str | None = None,
) -> AsyncGenerator[tuple[str, asyncio.subprocess.Process]]:
    delivery: dict[str, str] = {}
    if receipt_dsn is not None:
        delivery = {"ROUTER_RECEIPT_DSN": receipt_dsn, "ROUTER_RECEIPT_PRIVATE_KEY": _RECEIPT_KEY}
        if rotated:
            delivery.update(ROUTER_RECEIPT_PRIVATE_KEY=_NEXT_KEY, ROUTER_RECEIPT_PREVIOUS_PUBLIC_KEY=_RECEIPT_PUBLIC)
            if url is None:
                delivery["ROUTER_RECEIPT_PREVIOUS_PRIVATE_KEY"] = _RECEIPT_KEY
    command = [str(binary.resolve())]
    if isolate_to is not None:
        assert url is None and identity and receipt_dsn
        # The macOS test host also runs the platform stack. Restrict a fresh process
        # to its two database roles, real OpenFGA and the synthetic provider.
        sandbox = Path("/usr/bin/sandbox-exec")
        if sandbox.is_file():
            ports: set[int] = set()
            for address in (identity["ROUTER_IDENTITY_DSN"], receipt_dsn, identity["OPENFGA__API_URL"], isolate_to):
                target = urlsplit(address)
                assert target.hostname in {"127.0.0.1", "localhost"} and target.port
                ports.add(target.port)
            rules = " ".join(f'(remote tcp "localhost:{port}")' for port in sorted(ports))
            policy = f"(version 1) (allow default) (deny network-outbound) (allow network-outbound {rules})"
            command = [str(sandbox), "-p", policy, *command]
    process = await spawn_tool(
        *command,
        stderr=asyncio.subprocess.PIPE,
        env={
            **({**TEST_ROUTER_SIGNING_ENV, "ROUTER_INFERENCE_URL": replica, "ROUTER_INFERENCE_TOKEN": TEST_ROUTER_INFERENCE_TOKEN} if replica else {}),
            **({"ROUTER_INTENT_PUBLIC_KEY": TEST_ROUTER_SIGNING_ENV["ROUTER_INTENT_PUBLIC_KEY"]} if url or replica else {}),
            **delivery,
            **{name: value for name, value in (identity or {}).items() if url or name != "ROUTER_IDENTITY_PRIVATE_KEY"},
            "ROUTER_LISTEN": "127.0.0.1:0",
            **({"ROUTER_CONTROL_URL": url, "ROUTER_CONTROL_TOKEN": TEST_ROUTER_CONTROL_TOKEN} if url else {}),
        },
    )
    try:
        address = await _router_address(process, expected_error)
        yield f"http://{address}/v1", process
    finally:
        if process.returncode is None:
            process.terminate()
        _ = await asyncio.wait_for(process.wait(), timeout=10)
