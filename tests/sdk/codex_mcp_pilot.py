"""Local compatibility run. Build sdk/typescript first. No model calls."""

import asyncio
import json
import os
import re
import shutil
import socket
import sys
import tomllib
from collections.abc import MutableMapping
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import uvicorn
from platform_sdk import oauth
from platform_sdk.actions import ActionReceipt, AgentClient, MeetingSchedule, MeetingWindow
from platform_sdk.context_store import ContextsFile, PlatformContext
from platform_sdk.errors import EXIT_INVALID, PlatformCliError
from platform_sdk.http import PlatformClient
from playwright.async_api import async_playwright
from pydantic import TypeAdapter
from starlette.types import ASGIApp, Message, Receive, Send

from core.identity.mcp_clients import CLIENTS, OAUTH_PATH, RESOURCE_PATH
from core.integrations.mcp import MCP_PROTOCOL_VERSION
from core.types import JsonObject, parse_json_object, require_json_array, require_json_object


@asynccontextmanager
async def _codex(root: Path, *args: str):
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
        stderr=asyncio.subprocess.STDOUT,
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


async def _register(root: Path, base: str) -> None:
    """Install the exact Desktop URL before starting the server to keep login headless."""
    configure_codex(root)
    command = CLIENTS["Codex"].registration
    assert CLIENTS["Codex"].binary == "codex"
    async with asyncio.timeout(45):
        async with _codex(root, "mcp", "get", "linnex", "--json") as lookup:
            absent, _ = await lookup.communicate()
            assert lookup.returncode and b"No MCP server named 'linnex' found" in absent
        async with _codex(root, *command, base + RESOURCE_PATH) as register:
            _ = await register.communicate()
            assert register.returncode == 0
        async with _codex(root, "mcp", "get", "linnex", "--json") as lookup:
            registered, _ = await lookup.communicate()
            assert lookup.returncode == 0
            server = parse_json_object(registered)
            assert (
                server["enabled"]
                and require_json_object(server["transport"])["url"] == base + RESOURCE_PATH
            )


async def _request(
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


async def _catalog(rpc: asyncio.subprocess.Process) -> JsonObject:
    _ = await _request(
        rpc,
        1,
        "initialize",
        {"clientInfo": {"name": "mcp_pilot", "version": "1.0.0"}},
    )
    _ = await _request(rpc, None, "initialized", {})
    catalog = await _request(rpc, 2, "mcpServerStatus/list", {"detail": "full"})
    entries = (require_json_object(row) for row in require_json_array(catalog["data"]))
    entry = next(row for row in entries if row["name"] == "linnex")
    return require_json_object(entry["tools"])


async def check_native_codex(home: Path) -> None:
    async with _codex(home / ".codex", "app-server") as rpc:
        assert set(await _catalog(rpc)) == {"calendar_list", "linnex_help"}


@asynccontextmanager
async def _platform(root: Path, *args: str):
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "platform_sdk.cli",
        *args,
        cwd=root,
        env={
            "PATH": os.environ["PATH"],
            "NO_PROXY": "*",
            "PLATFORM_CONFIG": str(root / "profiles.toml"),
        },
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        yield process
    finally:
        if process.returncode is None:
            process.kill()
            _ = await process.wait()


@asynccontextmanager
async def _agent_browser(credential: str):
    async with async_playwright() as runtime:
        engine = await runtime.chromium.launch()
        try:
            context = await engine.new_context(locale="en", viewport={"width": 390, "height": 844})
            await context.add_cookies(
                [
                    {
                        "name": "auth_token",
                        "value": credential,
                        "domain": "127.0.0.1",
                        "path": OAUTH_PATH,
                        "httpOnly": True,
                        "sameSite": "Lax",
                    }
                ]
            )
            page = await context.new_page()
            yield page
        finally:
            await engine.close()


async def _check_cli(base: str, credential: str, root: Path) -> None:
    async with httpx.AsyncClient(
        base_url=base, trust_env=False, timeout=15, cookies={"auth_token": credential}
    ) as browser:

        async def approve(url: str, action: str) -> None:
            redirect = parse_qs(urlsplit(url).query)["redirect_uri"][0]
            async with httpx.AsyncClient(trust_env=False) as callback:
                assert (await callback.get(redirect + "?state=invalid")).status_code == 400
            async with _agent_browser(credential) as page:
                _ = await page.goto(url)
                assert await page.locator("html").get_attribute("lang") == "en"
                assert await page.locator("input:checked").count() == 0
                assert await page.locator('button[value="allow"]').is_disabled()
                assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                async with page.expect_response(base + OAUTH_PATH + "/consent") as response:
                    await page.get_by_role(
                        "button", name="Allow only " + action, exact=True
                    ).click()
                if (await response.value).status != 303:
                    raise AssertionError("Browser consent was not accepted")
                await page.wait_for_url(lambda address: address.startswith(redirect + "?"))
                assert (
                    await page.locator("body").inner_text()
                    == "Return to the terminal. You can close this tab."
                )

        async def login(action: str) -> None:
            async with _platform(root, "login", "--host", base, "--no-browser") as cli:
                assert cli.stderr is not None
                line = (await cli.stderr.readline()).decode().strip()
                if not line.startswith(base + OAUTH_PATH + "/authorize?"):
                    raise AssertionError("CLI did not produce an authorization URL")
                await approve(line, action)
                output, _ = await cli.communicate()
                assert cli.returncode == 0 and parse_json_object(output)["host"] == base

        path = root / "profiles.toml"
        backend = oauth.vault()
        try:
            await login("See Sync meeting times")
            profile = ContextsFile.model_validate(tomllib.loads(path.read_text())).contexts[
                "default"
            ]
            assert profile.host == base and path.stat().st_mode & 0o077 == 0
            account = profile.oauth_account
            async with _platform(root, "login", "--host", base, "--no-browser") as cli:
                output, error = await asyncio.wait_for(cli.communicate(), timeout=45)
                assert cli.returncode == 0 and parse_json_object(output)["host"] == base
                assert b"/authorize?" not in error
            assert (
                ContextsFile.model_validate(tomllib.loads(path.read_text())).contexts["default"]
                == profile
            )
            async with _platform(root, "whoami") as cli:
                output, _ = await cli.communicate()
                assert cli.returncode == 0
                assert set(require_json_array(parse_json_object(output)["methods"])) == {
                    "calendar_list",
                    "linnex_help",
                }
            window: MeetingWindow = {
                "start_at": "2025-02-01T08:00:00Z",
                "end_at": "2025-02-01T09:00:00Z",
                "limit": 5,
            }
            async with _platform(root, "calendar", "list", "--args", "-") as cli:
                data, _ = await cli.communicate(json.dumps(window).encode())
                assert cli.returncode == 0
                schedule = TypeAdapter(MeetingSchedule).validate_json(data, strict=True)
                assert (
                    schedule.get("source") == "sync" and schedule.get("complete_calendar") is False
                )
            first = await asyncio.to_thread(oauth.access_token, backend, base, account, root)
            await _check_sdks(root, base, first, schedule, window)
            settings = await browser.get(OAUTH_PATH + "/connections")
            handle = re.search(r'name="grant" value="([^"]+)"', settings.text)
            assert handle and "calendar.list" in settings.text
            async with _platform(root, "logout") as cli:
                output, _ = await cli.communicate()
                assert (
                    cli.returncode == 0 and parse_json_object(output)["disconnected"] == "default"
                )
            assert not path.exists()
            assert backend.get_password(oauth.vault_service(base), account) is None
            assert handle[1] not in (await browser.get(OAUTH_PATH + "/connections")).text
            response = await browser.post(
                RESOURCE_PATH,
                headers={"Authorization": "Bearer " + first},
                json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
            )
            assert response.status_code == 401

            await login("Propose new Wiki pages")
            async with _platform(root, "wiki", "create-page", "--args", "-") as cli:
                output, _ = await cli.communicate(
                    json.dumps({"title": "Draft", "markdown": "<img src=x> " + "W" * 200}).encode()
                )
                assert cli.returncode == 0
                draft = TypeAdapter(ActionReceipt).validate_json(output, strict=True)
            assert draft["status"] == "pending_approval"
            async with _agent_browser(credential) as page:
                _ = await page.goto(draft["review_url"])
                assert await page.locator("pre").inner_text() == "<img src=x> " + "W" * 200
                assert await page.locator("img").count() == 0
                assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                await page.get_by_role("button", name="Decline", exact=True).click()
                await page.get_by_role("heading", name="Proposal declined", exact=True).wait_for()
                assert await page.locator("button").count() == 0
            async with _platform(
                root, "action", "status", "--pending-action-id", draft["pending_action_id"]
            ) as cli:
                output, _ = await cli.communicate()
                assert cli.returncode == 0 and parse_json_object(output)["status"] == "rejected"
            async with _platform(root, "logout") as cli:
                _ = await cli.communicate()
                assert cli.returncode == 0 and not path.exists()
        finally:
            if path.is_file():
                record = ContextsFile.model_validate(tomllib.loads(path.read_text())).contexts[
                    "default"
                ]
                if record.host == base:
                    account = record.oauth_account
                    service = oauth.vault_service(base)
                    if backend.get_password(service, account) is not None:
                        backend.delete_password(service, account)


async def _check_sdks(
    profile: Path, base: str, credential: str, schedule: MeetingSchedule, window: MeetingWindow
) -> None:
    """Compare one grant, one interval and one rejected limit across all clients."""
    invalid: MeetingWindow = {**window, "limit": 0}
    async with httpx.AsyncClient(base_url=base, trust_env=False, timeout=30) as browser:
        response = await browser.post(
            RESOURCE_PATH,
            headers={
                "Authorization": "Bearer " + credential,
                "MCP-Protocol-Version": MCP_PROTOCOL_VERSION,
            },
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "calendar_list", "arguments": invalid},
            },
        )
        assert response.status_code == 200
        frame = parse_json_object(response.content)
        if "error" in frame:
            assert require_json_object(frame["error"])["code"] == -32602
            code = "mcp_invalid"
        else:
            result = require_json_object(frame["result"])
            assert result["isError"] is True and "structuredContent" not in result
            code = require_json_object(result["_meta"])["linnex/error"]
            assert isinstance(code, str) and code
    async with _platform(profile, "calendar", "list", "--args", "-") as cli:
        data, error = await cli.communicate(json.dumps(invalid).encode())
        assert cli.returncode == EXIT_INVALID and not data
        assert parse_json_object(error)["error_code"] == code
    client = PlatformClient(PlatformContext("default", base, credential, ""), timeout=30)
    try:
        calendar = AgentClient(client).calendar
        assert await calendar.list(**window) == schedule
        with pytest.raises(PlatformCliError) as exc:
            _ = await calendar.list(**invalid)
        assert exc.value.error_code == code
    finally:
        await client.close()

    # Pass the short-lived test fixture on stdin only.
    root = Path(__file__).resolve().parents[2] / "sdk/typescript"
    assert (root / "dist/index.js").is_file(), "Run npm --prefix sdk/typescript run build"
    node = await asyncio.create_subprocess_exec(
        "node",
        "--input-type=module",
        "-e",
        """
import {actions, AgentError, AgentSession} from "./dist/index.js"
import {readFileSync} from "node:fs"
import {deepStrictEqual, rejects} from "node:assert"
const {base,credential,schedule,window,invalid,code} = JSON.parse(readFileSync(0, "utf8"))
const service = actions(new AgentSession(base, credential))
deepStrictEqual(await service.calendar.list(window), schedule)
await rejects(service.calendar.list(invalid), e => e instanceof AgentError && e.code === code)
""",
        env={"PATH": os.environ["PATH"], "NO_PROXY": "*"},
        cwd=root,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        _ = await node.communicate(
            json.dumps(
                {
                    "base": base,
                    "credential": credential,
                    "schedule": schedule,
                    "window": window,
                    "invalid": invalid,
                    "code": code,
                }
            ).encode()
        )
        assert node.returncode == 0, "TypeScript calendar.list failed"
    finally:
        if node.returncode is None:
            node.kill()
            _ = await node.wait()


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


@pytest.mark.asyncio
@pytest.mark.timeout(340)
async def test_real_codex_oauth_and_tools(
    app: ASGIApp,
    frontend_app: ASGIApp,
    auth_token_system: str,
    wiki_page: dict[str, str],
    wiki_namespace: str,
) -> None:
    with TemporaryDirectory(prefix="mcp-pilot-") as folder, socket.socket() as sock:
        root = Path(folder)
        sock.bind(("127.0.0.1", 0))
        base = f"http://127.0.0.1:{sock.getsockname()[1]}"
        await _register(root, base)
        async with asyncio.timeout(300), serve_platform(app, frontend_app, sock) as statuses:
            try:
                await _check_cli(base, auth_token_system, root)
            except AssertionError as exc:
                exc.add_note(f"Local OAuth and MCP responses: {statuses}")
                raise
            async with _codex(root, *CLIENTS["Codex"].login, "--no-browser") as login:
                assert login.stdin and login.stdout
                while line := await login.stdout.readline():
                    match = re.search(r"http://127\.0\.0\.1:\d+/\S+", line.decode())
                    if match and match[0].startswith(base + OAUTH_PATH + "/authorize?"):
                        address = match[0]
                        break
                else:
                    raise AssertionError(
                        f"Codex could not discover or register the local server {statuses}"
                    )
                async with httpx.AsyncClient(
                    base_url=base,
                    trust_env=False,
                    timeout=15,
                    cookies={"auth_token": auth_token_system},
                ) as browser:
                    page = await browser.get(
                        address, headers={"X-Platform-Namespace": wiki_namespace}
                    )
                    if page.status_code != 200:
                        raise AssertionError(f"Consent HTTP {page.status_code}")
                    ticket = re.search(r'name="ticket" value="([^"]+)"', page.text)
                    assert ticket is not None
                    grant = await browser.post(
                        OAUTH_PATH + "/consent",
                        headers={"origin": base},
                        data={
                            "ticket": ticket[1],
                            "decision": "allow",
                            "methods": ["calendar.list", "wiki.get_markdown"],
                            "target.wiki": base + "/wiki/p/" + wiki_page["wiki_page_id"],
                        },
                    )
                    assert grant.status_code == 303
                    login.stdin.write(grant.headers["location"].encode() + b"\n")
                    await login.stdin.drain()
                    login.stdin.close()
                    _ = await login.stdout.read()
                    assert await login.wait() == 0, f"Codex exchange failed {statuses}"
                    async with _codex(root, "app-server") as rpc:
                        assert set(await _catalog(rpc)) == {
                            "calendar_list",
                            "linnex_help",
                            "wiki_get_markdown",
                        }, statuses
                        thread = await _request(
                            rpc, 3, "thread/start", {"ephemeral": True, "sandbox": "read-only"}
                        )
                        result = await _request(
                            rpc,
                            4,
                            "mcpServer/tool/call",
                            {
                                "threadId": require_json_object(thread["thread"])["id"],
                                "server": "linnex",
                                "tool": "calendar_list",
                                "arguments": {
                                    "start_at": "2025-02-01T08:00:00Z",
                                    "end_at": "2025-02-01T09:00:00Z",
                                    "limit": 5,
                                },
                            },
                        )
                        assert not result.get("isError"), statuses
                        assert require_json_object(result["structuredContent"])["source"] == "sync"
                        read_page: JsonObject = {
                            "threadId": require_json_object(thread["thread"])["id"],
                            "server": "linnex",
                            "tool": "wiki_get_markdown",
                            "arguments": {
                                "wiki_page_id": base + "/wiki/p/" + wiki_page["wiki_page_id"]
                            },
                        }
                        document = await _request(rpc, 5, "mcpServer/tool/call", read_page)
                        assert not document.get("isError"), statuses
                        markdown = require_json_object(document["structuredContent"])["markdown"]
                        assert isinstance(markdown, str) and "Заголовок" in markdown
                        settings = await browser.get(OAUTH_PATH + "/connections")
                        handle = re.search(r'name="grant" value="([^"]+)"', settings.text)
                        assert handle is not None
                        result = await browser.post(
                            OAUTH_PATH + "/disconnect",
                            headers={"origin": base},
                            data={"grant": handle[1]},
                        )
                        assert result.status_code == 303
                        after = len(statuses)
                        try:
                            denied = await _request(rpc, 6, "mcpServer/tool/call", read_page)
                        except AssertionError as exc:
                            if "RPC error" not in str(exc):
                                raise
                        else:
                            assert denied.get("isError") and not denied.get("structuredContent")
                        assert ("POST", RESOURCE_PATH, 401) in statuses[after:]
