"""Real client OAuth negotiation in temporary profiles. No model or provider login."""

import asyncio
import base64
import html
import json
import re
import shutil
import socket
import sys
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, unquote, urlsplit

import httpx
import pytest

from core.identity.mcp_clients import CLIENTS, EDITORS, OAUTH_PATH, RESOURCE_PATH, SETTINGS
from tests.sdk.codex_client import serve_platform
from tests.sdk.oauth_client import (
    approve_calendar,
    check_activity,
    clean_profile,
    client_process,
    disconnect,
    prepare_keychain,
    verify_catalog,
)


async def _consent_url(login, base, statuses):
    prefix = base + OAUTH_PATH + "/authorize?"
    output = ""
    while line := await login.stdout.readline():
        output += re.sub(r"\x1b\[[0-9;?]*[a-zA-Z]", "", line.decode(errors="replace"))
        start = output.find(prefix)
        if start >= 0:
            return output[start:].split()[0]
    else:
        raise AssertionError(f"Client never presented consent URL. HTTP {statuses}")


async def _authorize(login, base, token, statuses):
    url = await _consent_url(login, base, statuses)
    await approve_calendar(base, token, url, statuses)
    await login.stdout.read()
    assert await login.wait() == 0, statuses
    assert ("POST", OAUTH_PATH + "/token", 200) in statuses


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["Claude Code", "OpenCode"])
@pytest.mark.timeout(200)
async def test_cli_oauth(name, app, frontend_app, auth_token_system, system_user_id, di):
    binary = CLIENTS[name].binary
    install = CLIENTS[name].registration
    claude = binary == "claude"
    with TemporaryDirectory(prefix="linnex-mcp-") as folder, socket.socket() as sock:
        home = Path(folder)
        if claude:
            await asyncio.to_thread(prepare_keychain, home)
        sock.bind(("127.0.0.1", 0))
        base = f"http://127.0.0.1:{sock.getsockname()[1]}"
        async with client_process(home, binary, *install, base + RESOURCE_PATH) as setup:
            await setup.communicate()
            assert setup.returncode == 0
        async with serve_platform(app, frontend_app, sock) as statuses:
            command = list(CLIENTS[name].login)
            if claude:
                command.append("--no-browser")
            try:
                async with (
                    asyncio.timeout(65),
                    client_process(home, binary, *command, interactive=claude) as login,
                ):
                    await _authorize(login, base, auth_token_system, statuses)
                await verify_catalog(home, name, di, base, system_user_id, statuses)
            except (TimeoutError, AssertionError) as exc:
                raise AssertionError(f"{name} connection failed. HTTP {statuses}") from exc
            finally:
                await clean_profile(home, name, di, base, system_user_id)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(180)
async def test_cursor_agent_from_install_link(
    app, frontend_app, auth_token_system, system_user_id, di
):
    """Use the exact editor payload in an isolated Cursor CLI workspace."""
    with TemporaryDirectory(prefix="linnex-cursor-") as folder, socket.socket() as sock:
        home = Path(folder)
        sock.bind(("127.0.0.1", 0))
        base = f"http://127.0.0.1:{sock.getsockname()[1]}"
        consent = asyncio.Queue()
        async with serve_platform(app, frontend_app, sock, consent_requests=consent) as statuses:
            async with httpx.AsyncClient(
                base_url=base,
                trust_env=False,
                timeout=30,
                cookies={"auth_token": auth_token_system},
            ) as session:
                page = await session.get(OAUTH_PATH + "/connections")
                assert page.status_code == 200
            link = re.search(
                r'href="(cursor://anysphere.cursor-deeplink/mcp/install\?[^"]+)"', page.text
            )
            assert link
            query = parse_qs(urlsplit(html.unescape(link[1])).query)
            assert query["name"] == ["linnex"]
            config = json.loads(base64.b64decode(query["config"][0], validate=True))
            assert config == {"url": base + RESOURCE_PATH}
            profile = home / ".cursor"
            profile.mkdir()
            (profile / "mcp.json").write_text(
                json.dumps({"mcpServers": {query["name"][0]: config}})
            )
            binary = "cursor-agent"
            async with client_process(home, binary, "mcp", "enable", "linnex") as enable:
                await enable.communicate()
                assert enable.returncode == 0
            try:
                async with (
                    asyncio.timeout(65),
                    client_process(home, binary, "mcp", "login", "linnex") as login,
                ):
                    # Versions differ in whether they print the link or open it directly.
                    browser = asyncio.create_task(consent.get())
                    terminal = asyncio.create_task(_consent_url(login, base, statuses))
                    try:
                        await asyncio.wait({browser, terminal}, return_when=asyncio.FIRST_COMPLETED)
                        url = (
                            base + OAUTH_PATH + "/authorize?" + browser.result()
                            if browser.done()
                            else terminal.result()
                        )
                    finally:
                        for task in (browser, terminal):
                            task.cancel()
                        await asyncio.gather(browser, terminal, return_exceptions=True)
                    await approve_calendar(base, auth_token_system, url, statuses)
                    await login.communicate()
                    assert login.returncode == 0
                async with client_process(home, binary, "mcp", "list-tools", "linnex") as tools:
                    output, _ = await asyncio.wait_for(tools.communicate(), 45)
                    assert tools.returncode == 0
                    assert all(key in output for key in (b"linnex_help", b"calendar_list"))
                    assert b"wiki_get_markdown" not in output
                await check_activity(di, base, system_user_id, statuses)
            except (TimeoutError, AssertionError) as exc:
                raise AssertionError(f"Cursor CLI login failed. HTTP {statuses}") from exc
            finally:
                await disconnect(di, base, system_user_id)


@pytest.mark.asyncio
@pytest.mark.timeout(180)
async def test_native_plugin_install(tmp_path: Path):
    from deploy.scripts import agent_stores

    source = agent_stores.build(tmp_path / "packages", agent_stores.versions(False)) / "marketplace"
    (tmp_path / ".codex").mkdir()
    async def run(*command: str) -> bytes:
        async with client_process(tmp_path, *command) as process:
            output, _ = await process.communicate()
            assert process.returncode == 0, output.decode(errors="replace")
            assert b"Skipped MCP server" not in output, output.decode(errors="replace")
            return output

    _ = await run("claude", "plugin", "validate", "--strict", "--profile", "directory", str(source / "plugins/claude"))
    for client in ("claude", "codex", "copilot"):
        if client == "copilot" and not shutil.which(client):
            continue
        _ = await run(client, "plugin", "marketplace", "add", str(source))
        _ = await run(client, "plugin", "add" if client == "codex" else "install", "linnex@linnex-plugins")
        if client == "copilot":
            assert b"linnex@linnex-plugins" in await run(client, "plugin", "list")
    if shutil.which("agy"):
        _ = await run("agy", "plugin", "validate", str(source.parent / "portable.zip"))
        _ = await run("agy", "plugin", "install", str(source / "plugins/portable"))
        installed = tmp_path / ".gemini/config/plugins/linnex/mcp.json"
        assert installed.read_bytes() == (source / "plugins/portable/mcp.json").read_bytes()
    if shutil.which("mcp-publisher"):
        _ = await run("mcp-publisher", "validate", str(source / "server.json"))
    for profile, manifest in ((".codex", "mcp.json"), (".claude", ".mcp.json")):
        (path,) = (tmp_path / profile / "plugins/cache/linnex-plugins/linnex").glob(f"*/{manifest}")
        assert json.loads(path.read_bytes())["mcpServers"]["linnex"]["url"] == agent_stores.RESOURCE


@pytest.mark.asyncio
@pytest.mark.timeout(180)
@pytest.mark.skipif(not shutil.which("gemini"), reason="Requires Gemini CLI")
async def test_gemini_plugin_install(tmp_path: Path):
    from deploy.scripts import agent_stores

    source = agent_stores.build(tmp_path / "packages", agent_stores.versions(False)) / "marketplace"
    for command in (("validate", str(source)), ("install", str(source), "--consent")):
        async with client_process(tmp_path, "gemini", "extensions", *command) as process:
            output, _ = await process.communicate(b"y\n")
            assert process.returncode == 0, output.decode(errors="replace")
    installed = tmp_path / ".gemini/extensions/linnex/gemini-extension.json"
    assert installed.read_bytes() == (source / installed.name).read_bytes()


def _vscode_cli() -> str | None:
    if sys.platform != "darwin":
        return shutil.which("code")
    for apps in (Path("/Applications"), Path.home() / "Applications"):
        cli = apps / "Visual Studio Code.app/Contents/Resources/app/bin/code"
        if cli.is_file():
            return str(cli)
    return None


@pytest.mark.asyncio
async def test_vscode_install_payload(tmp_path: Path):
    cli = _vscode_cli()
    if cli is None:
        pytest.skip("Requires VS Code CLI")
    resource = "https://example.invalid" + RESOURCE_PATH
    link = EDITORS["VS Code"].link(resource)
    assert link.startswith("vscode:mcp/install?")
    data = tmp_path / "data"
    async with client_process(
        tmp_path,
        cli,
        "--user-data-dir",
        str(data),
        "--extensions-dir",
        str(tmp_path / "extensions"),
        "--add-mcp",
        unquote(urlsplit(link).query),
    ) as process:
        output, _ = await process.communicate()
        assert process.returncode == 0, output.decode(errors="replace")
    config = json.loads((data / "User/mcp.json").read_bytes())
    assert config["servers"] == {"linnex": {"type": "http", "url": resource}}


@pytest.mark.asyncio
@pytest.mark.timeout(180)
@pytest.mark.parametrize(
    "client,filename",
    [
        ("GitHub Copilot", ".copilot/mcp-config.json"),
        ("Gemini CLI", ".gemini/settings.json"),
        ("Antigravity", ".gemini/config/mcp_config.json"),
    ],
)
async def test_web_registration_command(tmp_path: Path, client: str, filename: str):
    """Run exactly the command copied from the registry in a clean CLI profile."""
    import shlex

    resource = "https://example.invalid" + RESOURCE_PATH
    command = CLIENTS[client]
    if not shutil.which(command.binary):
        pytest.skip(f"Requires {client}")
    async with client_process(tmp_path, *shlex.split(command.command(resource))) as process:
        await process.communicate()
        assert process.returncode == 0
    servers = json.loads((tmp_path / filename).read_bytes())["mcpServers"]
    if client == "Antigravity":
        assert servers == {"linnex": {"disabled": False, "serverUrl": resource}}
    else:
        assert servers == {
            "linnex": {
                "url": resource,
                "type": "http",
                **({"tools": ["*"]} if client == "GitHub Copilot" else {}),
            }
        }


@pytest.mark.asyncio
@pytest.mark.timeout(90)
@pytest.mark.skipif(not shutil.which("devin"), reason="Requires Devin CLI")
async def test_devin_reads_shared_settings(tmp_path: Path):
    resource = "https://example.invalid" + RESOURCE_PATH
    profile, = [item for label, item in SETTINGS.items() if "Devin CLI" in label]
    path = tmp_path / "devin/mcp_config.json"
    path.parent.mkdir()
    _ = path.write_text(profile.payload(resource))
    before = path.read_bytes()
    async with client_process(tmp_path, "devin", "mcp", "get", "linnex", "--process-model", "in-process") as process:
        output, _ = await process.communicate()
        assert process.returncode == 0 and resource.encode() in output
    assert path.read_bytes() == before


@pytest.mark.asyncio
@pytest.mark.timeout(120)
@pytest.mark.skipif(not shutil.which("vibe"), reason="Requires Vibe Code CLI")
async def test_vibe_registration(tmp_path: Path):
    resource = "https://example.invalid" + RESOURCE_PATH
    command = CLIENTS["Mistral Vibe"]
    path = tmp_path / ".vibe/config.toml"

    async def register(url: str) -> int:
        async with client_process(tmp_path, command.binary, *command.registration, url, "--no-login") as process:
            _ = await process.communicate()
            assert process.returncode is not None
            return process.returncode

    assert await register(resource) == 0
    before = path.read_bytes()
    config = tomllib.loads(before.decode())
    server, = config["mcp_servers"]
    assert server["name"] == "linnex" and server["url"] == resource
    assert server["transport"] == "streamable-http" and server["auth"]["type"] == "oauth"
    assert await register(resource) == 0
    assert path.read_bytes() == before
    assert await register("https://other.invalid" + RESOURCE_PATH) != 0
    assert path.read_bytes() == before
