"""Local compatibility run. No model calls."""

import asyncio
import json
import os
import re
import sys
import tomllib
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

import httpx2
import pytest
from platform_sdk import oauth
from platform_sdk.actions import ActionReceipt, AgentClient, MeetingSchedule, MeetingWindow
from platform_sdk.context_store import ContextsFile, PlatformContext
from platform_sdk.errors import EXIT_INVALID, PlatformCliError
from platform_sdk.http import PlatformClient
from playwright.async_api import Browser, Page, Route
from pydantic import TypeAdapter
from starlette.types import ASGIApp

from core.identity.mcp_clients import CLIENTS, OAUTH_PATH, RESOURCE_PATH
from core.integrations.mcp import MCP_PROTOCOL_VERSION
from core.types import JsonObject, parse_json_object, require_json_array, require_json_object
from tests.fixtures.chromium import Browsers
from tests.fixtures.process import spawn_tool
from tests.fixtures.shared_setup import SharedSetup
from tests.sdk.codex_client import (
    codex_catalog,
    codex_process,
    codex_request,
    configure_codex,
    serve_platform,
)
from tests.sdk.typescript import SDK, build_sdk


async def _register(root: Path, base: str) -> None:
    """Install the exact Desktop URL before starting the server to keep login headless."""
    configure_codex(root)
    command = CLIENTS["Codex"].registration
    assert CLIENTS["Codex"].binary == "codex"
    async with asyncio.timeout(45):
        async with codex_process(root, "mcp", "get", "linnex", "--json") as lookup:
            _, error = await lookup.communicate()
            assert lookup.returncode and b"No MCP server named 'linnex' found" in error
        async with codex_process(root, *command, base + RESOURCE_PATH) as register:
            _ = await register.communicate()
            assert register.returncode == 0
        async with codex_process(root, "mcp", "get", "linnex", "--json") as lookup:
            registered, _ = await lookup.communicate()
            assert lookup.returncode == 0
            server = parse_json_object(registered)
            assert (
                server["enabled"]
                and require_json_object(server["transport"])["url"] == base + RESOURCE_PATH
            )


@asynccontextmanager
async def _platform(root: Path, *args: str):
    process = await spawn_tool(
        sys.executable,
        "-m",
        "platform_sdk.cli",
        *args,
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
async def _agent_browser(credential: str, engine: Browser):
    context = await engine.new_context(locale="en", viewport={"width": 390, "height": 844})
    try:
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
        await context.close()


async def _check_sources(page: Page) -> None:
    requests: list[str] = []

    async def sources(route: Route) -> None:
        request = route.request
        assert request.headers.get("x-platform-namespace")
        assert "referer" not in request.headers
        requests.append(request.method)
        if request.url.endswith("/documents/api/v1/catalogs"):
            assert request.method == "GET"
            await route.fulfill(json={"items": [
                *({"catalog_id": f"box_{n}", "title": f"Folder {n}"} for n in range(55)),
                {"catalog_id": "orders", "title": "Orders"},
                {"catalog_id": "legal", "title": "Legal"},
                {"catalog_id": "a", "parent_catalog_id": "orders", "title": "2026", "rag_index_enabled": True},
                {"catalog_id": "b", "parent_catalog_id": "legal", "title": "2026"},
                {"catalog_id": "c", "parent_catalog_id": "c", "title": "<img src=x>"},
            ]})
        elif request.method == "POST":
            assert request.post_data_json == {}
            await route.fulfill(json={"banks": [
                {"namespace": "archive", "read_only": True},
                {"namespace": "delivery", "read_only": False},
            ]})
        else:
            assert request.method == "GET"
            await route.fulfill(json={
                "offset": 0, "total": 1,
                "items": [{"name": "sales", "namespace_id": "test:sales"}],
            })

    await page.route("**/networkle/api/v1/memory/catalog", sources)
    await page.route("**/rag/api/v1/namespaces?*", sources)
    await page.route("**/documents/api/v1/catalogs", sources)
    bank = page.locator('input[name="target.networkle"]')
    summary = page.locator('[data-scope="networkle"]')
    assert "All items you can access" in await summary.inner_text()
    panel = page.locator('[data-source="networkle"]')
    await panel.locator("summary").click()
    await panel.get_by_role("button", name="archive Read only").wait_for()
    assert await bank.input_value() == ""
    await panel.get_by_role("searchbox").fill("Del")
    assert await panel.locator("button:visible").count() == 1
    await panel.get_by_role("button", name="delivery").click()
    assert await bank.input_value() == "delivery"
    assert await summary.locator("dd").inner_text() == "delivery"
    collection = page.locator('input[name="partition.rag"]')
    workspace = page.locator('input[name="target.rag"]')
    await workspace.fill("legal")
    await collection.fill("contracts")
    panel = page.locator('[data-source="rag"]')
    await panel.locator("summary").click()
    await panel.get_by_role("button", name="sales", exact=True).click()
    assert await workspace.input_value() == "sales" and not await collection.input_value()
    assert await collection.evaluate("el => el === document.activeElement")
    assert await page.locator("input:checked").count() == 2
    assert requests == ["POST", "GET"]
    await workspace.fill("")
    await page.get_by_role("button", name="Compare a file with project memory").click()
    assert await page.locator('[data-limit-for]:visible').count() == 2
    mail = page.locator('input[name="target.mail"]')
    assert await mail.is_hidden()
    await page.get_by_role("button", name="Show limits for other services").click()
    assert await mail.is_visible()
    assert await page.locator("input:checked").count() == 3
    await page.get_by_role("button", name="Compare a file with project memory").click()
    assert await mail.is_hidden()
    panel = page.locator('[data-source="documents"]')
    await panel.locator("summary").click()
    await panel.get_by_role("button", name="Folder 0", exact=False).wait_for()
    assert await panel.locator("[data-list] button").count() == 40
    await panel.get_by_role("button", name="Load more").click()
    assert await panel.locator("[data-list] button").count() == 60
    assert await panel.locator("img").count() == 0
    await panel.get_by_role("searchbox").fill("2026")
    assert await panel.locator("[data-list] button").count() == 2
    await panel.get_by_role("button", name="Orders / 2026 Semantic search enabled").click()
    assert await page.locator('input[name="target.documents"]').input_value() == "a"
    assert await page.locator('[data-scope="documents"] dd').inner_text() == "Orders / 2026 · a"
    assert await page.locator("input:checked").count() == 3
    assert requests == ["POST", "GET", "GET"]


async def _check_cli(base: str, credential: str, root: Path, engine: Browser) -> None:
    async with httpx2.AsyncClient(
        base_url=base, trust_env=False, timeout=15, cookies={"auth_token": credential}
    ) as browser:

        async def approve(url: str, action: str) -> None:
            redirect = parse_qs(urlsplit(url).query)["redirect_uri"][0]
            async with httpx2.AsyncClient(trust_env=False) as callback:
                assert (await callback.get(redirect + "?state=invalid")).status_code == 400
            async with _agent_browser(credential, engine) as page:
                _ = await page.goto(url)
                assert await page.locator("html").get_attribute("lang") == "en"
                assert await page.locator("input:checked").count() == 0
                assert await page.locator('button[value="allow"]').is_disabled()
                search = page.get_by_role("searchbox", name="Find tasks and tools")
                await search.fill("stock_availability")
                matches = page.locator("[data-preset]:visible")
                assert await matches.count() == 2
                assert await page.get_by_role("button", name="Check stock across warehouses").is_visible()
                await search.fill("stock_availability shop_offers")
                assert await matches.count() == 1
                assert await page.locator("input:checked").count() == 0
                await search.fill("")
                await page.get_by_role("button", name="All tasks").click()
                for name, actions, target in (
                    ("Check meeting times from an email", ["mail.get_thread", "calendar.list"], "mail"),
                    ("Compare a contract with project memory", ["networkle.memory_recall", "rag.search"], "networkle"),
                ):
                    await page.get_by_role("button", name=name).click()
                    assert await page.locator("input:checked").count() == len(actions)
                    for method in actions:
                        assert await page.locator(f'input[value="{method}"]').is_checked()
                    assert await page.locator(f'input[name="target.{target}"]').evaluate("el => el === document.activeElement")
                await _check_sources(page)
                summary = page.locator('[data-scope="networkle"]')
                await page.get_by_role("button", name="Compare Wiki and a Sync thread").click()
                assert await summary.is_hidden()
                assert await page.locator("input:checked").count() == 2
                assert await page.locator('input[value="wiki.get_markdown"]').is_checked()
                assert await page.locator('input[value="sync.list_thread_messages"]').is_checked()
                await page.get_by_role("button", name="Find a document quote").click()
                assert await page.locator("input:checked").count() == 1
                await page.locator('button[value="allow"]').click()
                assert page.url == url
                assert await page.locator('input[name="target.rag"]').evaluate("el => el === document.activeElement")
                await page.get_by_role("button", name="Recall a project decision").click()
                assert await page.locator('input[value="networkle.memory_recall"]').is_checked()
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
                    # Only expose the diagnostic category. stderr may contain a private login URL.
                    code = re.search(r'"error_code":\s*"([a-zA-Z0-9_]+)"', line)
                    category = code[1] if code else ("unexpected stderr" if line else "EOF")
                    raise AssertionError(f"CLI did not produce an authorization URL ({category})")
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
            async with _agent_browser(credential, engine) as page:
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
    async with httpx2.AsyncClient(base_url=base, trust_env=False, timeout=30) as browser:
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
        cwd=SDK,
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


@pytest.fixture(scope="session")
async def typescript_sdk(shared_setup: SharedSetup) -> None:
    await build_sdk(shared_setup)


@pytest.mark.usefixtures("typescript_sdk")
@pytest.mark.asyncio
@pytest.mark.timeout(340)
async def test_real_codex_oauth_and_tools(
    unused_tcp_port: int,
    browsers: Browsers,
    app: ASGIApp,
    frontend_app: ASGIApp,
    auth_token_system: str,
    wiki_page: dict[str, str],
    wiki_namespace: str,
) -> None:
    with TemporaryDirectory(prefix="mcp-pilot-") as folder:
        root = Path(folder)
        base = f"http://127.0.0.1:{unused_tcp_port}"
        await _register(root, base)
        async with asyncio.timeout(300), serve_platform(app, frontend_app, unused_tcp_port) as statuses:
            try:
                await _check_cli(base, auth_token_system, root, await browsers.get("chromium-no-media"))
            except AssertionError as exc:
                exc.add_note(f"Local OAuth and MCP responses: {statuses}")
                raise
            async with codex_process(root, *CLIENTS["Codex"].login, "--no-browser") as login:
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
                async with httpx2.AsyncClient(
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
                    async with codex_process(root, "app-server") as rpc:
                        assert set(await codex_catalog(rpc)) == {
                            "calendar_list",
                            "linnex_help",
                            "wiki_get_markdown",
                        }, statuses
                        thread = await codex_request(
                            rpc, 3, "thread/start", {"ephemeral": True, "sandbox": "read-only"}
                        )
                        result = await codex_request(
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
                        document = await codex_request(rpc, 5, "mcpServer/tool/call", read_page)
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
                            denied = await codex_request(rpc, 6, "mcpServer/tool/call", read_page)
                        except AssertionError as exc:
                            if "RPC error" not in str(exc):
                                raise
                        else:
                            assert denied.get("isError") and not denied.get("structuredContent")
                        assert ("POST", RESOURCE_PATH, 401) in statuses[after:]
