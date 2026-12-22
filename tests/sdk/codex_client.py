import asyncio
import json
import os
import shutil
import socket
from collections.abc import MutableMapping
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from starlette.types import ASGIApp, Message, Receive, Send

from core.identity.mcp_clients import OAUTH_PATH, RESOURCE_PATH
from core.types import JsonObject, parse_json_object, require_json_array, require_json_object


@asynccontextmanager
async def codex_process(root: Path, *args: str):
    binary = shutil.which("codex")
    assert binary is not None, "Codex CLI must be installed to run this explicit pilot"
    process = await asyncio.create_subprocess_exec(
        binary,
        *args,
        cwd=root,
        env={
            "PATH": os.environ["PATH"],
            "HOME": str(root),
            "CODEX_HOME": str(root),
            "NO_PROXY": "*",
            "BROWSER": "/usr/bin/false",
            "TERM": "dumb",
            "RUST_LOG": "off",
        },
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        # Keep diagnostics out of JSON. Interactive commands can print the login URL on either stream.
        stderr=asyncio.subprocess.PIPE if "--json" in args else asyncio.subprocess.STDOUT,
    )
    try:
        yield process
    finally:
        if process.returncode is None:
            process.kill()
            _ = await process.wait()


def configure_codex(root: Path) -> None:
    root.mkdir(exist_ok=True)
    _ = (root / "config.toml").write_text(
        'mcp_oauth_credentials_store = "file"\ncli_auth_credentials_store = "file"\n',
        encoding="utf-8",
    )


async def codex_request(
    process: asyncio.subprocess.Process, index: int | None, method: str, params: JsonObject
) -> JsonObject:
    assert process.stdin and process.stdout
    data: JsonObject = {"method": method, "params": params}
    if index is not None:
        data["id"] = index
    process.stdin.write(json.dumps(data).encode() + b"\n")
    await process.stdin.drain()
    if index is None:
        return {}
    while raw := await process.stdout.readline():
        if not raw.startswith(b"{"):
            continue
        reply = parse_json_object(raw)
        if reply.get("id") == index and "method" not in reply:
            if "error" in reply:
                raise AssertionError(
                    f"{method}: RPC error {require_json_object(reply['error'])['code']}"
                )
            return require_json_object(reply["result"])
    raise AssertionError(f"Codex closed the pipe during {method}")


async def codex_catalog(rpc: asyncio.subprocess.Process) -> JsonObject:
    _ = await codex_request(
        rpc,
        1,
        "initialize",
        {"clientInfo": {"name": "mcp_pilot", "version": "1.0.0"}},
    )
    _ = await codex_request(rpc, None, "initialized", {})
    catalog = await codex_request(rpc, 2, "mcpServerStatus/list", {"detail": "full"})
    entries = (require_json_object(row) for row in require_json_array(catalog["data"]))
    entry = next(row for row in entries if row["name"] == "linnex")
    return require_json_object(entry["tools"])


async def check_native_codex(home: Path) -> None:
    async with codex_process(home / ".codex", "app-server") as rpc:
        assert set(await codex_catalog(rpc)) == {"calendar_list", "linnex_help"}


@asynccontextmanager
async def serve_platform(
    app: ASGIApp,
    frontend_app: ASGIApp,
    sock: socket.socket,
    *,
    consent_requests: asyncio.Queue[str] | None = None,
):
    statuses: list[tuple[str, str, int]] = []

    async def ingress(scope: MutableMapping[str, object], receive: Receive, send: Send) -> None:
        path = scope["path"]
        method = scope["method"]
        assert isinstance(path, str) and isinstance(method, str)
        if consent_requests is not None and path == OAUTH_PATH + "/authorize":
            query = scope["query_string"]
            assert isinstance(query, bytes)
            consent_requests.put_nowait(query.decode("ascii"))

        async def trace(message: Message) -> None:
            if message["type"] == "http.response.start":
                if path.startswith(("/.well-known/", OAUTH_PATH, RESOURCE_PATH)):
                    statuses.append((method, path, message["status"]))
            await send(message)

        target = app if path.startswith("/flows/") else frontend_app
        await target(scope, receive, trace)

    config = uvicorn.Config(
        ingress, lifespan="off", access_log=False, log_config=None, proxy_headers=False, ws="none"
    )
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        while not server.started:
            if task.done():
                await task
            await asyncio.sleep(0.05)
        yield statuses
    finally:
        server.should_exit = True
        await task
