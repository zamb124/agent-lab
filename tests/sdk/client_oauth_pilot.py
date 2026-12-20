"""Real client OAuth negotiation in temporary profiles. No model or provider login."""

import asyncio
import base64
import html
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tomllib
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
from urllib.parse import parse_qs, unquote, urlsplit

import httpx
import pytest

from core.identity.mcp_clients import CLIENTS, EDITORS, OAUTH_PATH, RESOURCE_PATH, SETTINGS
from tests.sdk.codex_mcp_pilot import check_native_codex, serve_platform


def prepare_keychain(home: Path) -> None:
    """A new macOS home has no default keychain. Never touch the signed-in profile."""
    if sys.platform != "darwin":
        return
    assert home.resolve().is_relative_to(Path(gettempdir()).resolve())
    env = {"HOME": str(home), "PATH": os.environ["PATH"]}

    def security(*args: str) -> bytes:
        result = subprocess.run(  # noqa: S603
            ["/usr/bin/security", *args], cwd=home, env=env, capture_output=True, timeout=15
        )
        if result.returncode:
            raise RuntimeError("Isolated keychain operation failed: " + args[0])
        return result.stdout.strip()

    assert not security("list-keychains", "-d", "user")
    directory = home / "Library/Keychains"
    directory.mkdir(parents=True)
    key = directory / "login.keychain-db"
    security("create-keychain", "-p", secrets.token_urlsafe(30), str(key))
    default = security("default-keychain", "-d", "user").decode().strip('"')
    assert Path(default).samefile(key)


@asynccontextmanager
async def _cli(home, program, *arguments, interactive=False):
    executable = shutil.which(program)
    assert executable, f"Missing {program}"
    master = slave = None
    if interactive:
        master, slave = os.openpty()
    try:
        process = await asyncio.create_subprocess_exec(
            executable,
            *arguments,
            cwd=home,
            env={
                "PATH": os.environ["PATH"],
                "HOME": str(home),
                "USERPROFILE": str(home),
                # Keychain lookups need the same account as the native app's
                # login process, even when both share the same private home.
                **{k: os.environ[k] for k in ("USER", "LOGNAME") if k in os.environ},
                "CODEX_HOME": str(home / ".codex"),
                "NO_PROXY": "*",
                "CLAUDE_CONFIG_DIR": str(home / ".claude"),
                "XDG_CONFIG_HOME": str(home),
                "XDG_DATA_HOME": str(home / ".local/share"),
                "XDG_CACHE_HOME": str(home / ".cache"),
                "XDG_STATE_HOME": str(home / ".local/state"),
                "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
                "OPENCODE_DISABLE_MODELS_FETCH": "1",
                "OPENCODE_DISABLE_AUTOUPDATE": "1",
                "TERM": "dumb",
                "NO_COLOR": "1",
                "COLUMNS": "2400",
            },
            stdin=slave if interactive else asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            yield process
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
    finally:
        for fd in (master, slave):
            if fd is not None:
                os.close(fd)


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


async def approve_calendar(base, token, url, statuses):
    assert url.startswith(base + OAUTH_PATH + "/authorize?")
    query = parse_qs(urlsplit(url).query)
    async with httpx.AsyncClient(
        base_url=base, trust_env=False, timeout=30, cookies={"auth_token": token}
    ) as browser:
        page = await browser.get(url)
        if page.status_code != 200:
            raise AssertionError(f"Consent failed, fields {sorted(query)}. HTTP {statuses}")
        ticket = re.search(r'name="ticket" value="([^"]+)"', page.text)
        assert ticket
        decision = await browser.post(
            OAUTH_PATH + "/consent",
            headers={"Origin": base},
            data={"ticket": ticket[1], "only": "calendar.list"},
        )
        assert decision.status_code == 303
        redirect = decision.headers["location"]
        assert redirect.startswith(query["redirect_uri"][0] + "?")
        # Use the callback actually bound by the client, including Claude Code
        # in no-browser mode. Never paste a code into an unverified terminal.
        async with httpx.AsyncClient(trust_env=False, timeout=15) as callback:
            finished = await callback.get(redirect)
            assert finished.is_success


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
        async with _cli(home, binary, *install, base + RESOURCE_PATH) as setup:
            await setup.communicate()
            assert setup.returncode == 0
        async with serve_platform(app, frontend_app, sock) as statuses:
            command = list(CLIENTS[name].login)
            if claude:
                command.append("--no-browser")
            try:
                async with (
                    asyncio.timeout(65),
                    _cli(home, binary, *command, interactive=claude) as login,
                ):
                    await _authorize(login, base, auth_token_system, statuses)
                await verify_catalog(home, name, di, base, system_user_id, statuses)
            except (TimeoutError, AssertionError) as exc:
                raise AssertionError(f"{name} connection failed. HTTP {statuses}") from exc
            finally:
                await clean_profile(home, name, di, base, system_user_id)


async def _claude_catalog(home, binary):
    """Run the installed agent's control channel without submitting a prompt."""
    async with _cli(
        home,
        binary,
        "--print",
        "--verbose",
        "--input-format",
        "stream-json",
        "--output-format",
        "stream-json",
        "--no-session-persistence",
    ) as process:
        request_id = 0

        async def control(subtype):
            nonlocal request_id
            request_id += 1
            command = {
                "type": "control_request",
                "request_id": str(request_id),
                "request": {"subtype": subtype},
            }
            assert process.stdin is not None and process.stdout is not None
            process.stdin.write(json.dumps(command).encode() + b"\n")
            await process.stdin.drain()
            while line := await process.stdout.readline():
                if not line.startswith(b"{"):
                    continue
                item = json.loads(line)
                if item.get("type") != "control_response":
                    continue
                response = item["response"]
                if response["request_id"] == str(request_id):
                    if response["subtype"] != "success":
                        raise AssertionError(f"Claude failed to execute {subtype}")
                    return response["response"]
            raise AssertionError("Claude exited before MCP initialization")

        await control("initialize")
        while True:
            state = await control("mcp_status")
            server = next((s for s in state["mcpServers"] if s["name"] == "linnex"), None)
            if server and server["status"] not in {"pending", "connecting"}:
                assert server["status"] == "connected"
                names = {tool["name"] for tool in server.get("tools", [])}
                if names:
                    assert {name.removeprefix("mcp__linnex__") for name in names} == {
                        "calendar_list",
                        "linnex_help",
                    }
                    return
            await asyncio.sleep(0.25)


async def verify_catalog(home, name, di, base, system_user_id, statuses):
    binary = CLIENTS[name].binary
    async with asyncio.timeout(45):
        if binary == "claude":
            await _claude_catalog(home, binary)
        elif binary == "codex":
            await check_native_codex(home)
        else:
            async with _cli(home, binary, "mcp", "list", "--pure") as check:
                await check.communicate()
                assert check.returncode == 0
    await _check_activity(di, base, system_user_id, statuses)


async def _check_activity(di, base, system_user_id, statuses):
    entries = await di.mcp_access.connections(base, "system", system_user_id)
    assert len(entries) == 1
    assert entries[0].grant.methods == ["calendar.list"]
    assert entries[0].connected
    assert ("GET", RESOURCE_PATH, 401) not in statuses
    assert ("POST", RESOURCE_PATH, 403) not in statuses
    assert ("POST", OAUTH_PATH + "/token", 200) in statuses


async def clean_profile(home, name, di, base, system_user_id):
    binary = CLIENTS[name].binary
    await _disconnect(di, base, system_user_id)
    async with _cli(home, binary, "mcp", "logout", "linnex") as logout:
        await asyncio.wait_for(logout.communicate(), 30)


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
            async with _cli(home, binary, "mcp", "enable", "linnex") as enable:
                await enable.communicate()
                assert enable.returncode == 0
            try:
                async with (
                    asyncio.timeout(65),
                    _cli(home, binary, "mcp", "login", "linnex") as login,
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
                async with _cli(home, binary, "mcp", "list-tools", "linnex") as tools:
                    output, _ = await asyncio.wait_for(tools.communicate(), 45)
                    assert tools.returncode == 0
                    assert all(key in output for key in (b"linnex_help", b"calendar_list"))
                    assert b"wiki_get_markdown" not in output
                await _check_activity(di, base, system_user_id, statuses)
            except (TimeoutError, AssertionError) as exc:
                raise AssertionError(f"Cursor CLI login failed. HTTP {statuses}") from exc
            finally:
                await _disconnect(di, base, system_user_id)


async def _disconnect(di, base, system_user_id):
    for entry in await di.mcp_access.connections(base, "system", system_user_id):
        await di.mcp_access.disconnect(base, "system", system_user_id, entry.grant_id)


@pytest.mark.asyncio
@pytest.mark.timeout(180)
async def test_native_plugin_install(tmp_path: Path):
    from deploy.scripts import agent_stores

    source = agent_stores.build(tmp_path / "packages", agent_stores.versions(False)) / "marketplace"
    (tmp_path / ".codex").mkdir()
    async def run(*command: str) -> bytes:
        async with _cli(tmp_path, *command) as process:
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
        async with _cli(tmp_path, "gemini", "extensions", *command) as process:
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
    async with _cli(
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
    async with _cli(tmp_path, *shlex.split(command.command(resource))) as process:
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
    async with _cli(tmp_path, "devin", "mcp", "get", "linnex", "--process-model", "in-process") as process:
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
        async with _cli(tmp_path, command.binary, *command.registration, url, "--no-login") as process:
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
