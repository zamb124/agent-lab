import asyncio
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import gettempdir
from urllib.parse import parse_qs, urlsplit

import httpx2

from core.identity.mcp_clients import CLIENTS, OAUTH_PATH, RESOURCE_PATH
from tests.sdk.codex_client import check_native_codex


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
async def client_process(home, program, *arguments, interactive=False):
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


async def approve_calendar(base, token, url, statuses):
    assert url.startswith(base + OAUTH_PATH + "/authorize?")
    query = parse_qs(urlsplit(url).query)
    async with httpx2.AsyncClient(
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
        async with httpx2.AsyncClient(trust_env=False, timeout=15) as callback:
            finished = await callback.get(redirect)
            assert finished.is_success


async def _claude_catalog(home, binary):
    """Run the installed agent's control channel without submitting a prompt."""
    async with client_process(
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
            async with client_process(home, binary, "mcp", "list", "--pure") as check:
                await check.communicate()
                assert check.returncode == 0
    await check_activity(di, base, system_user_id, statuses)


async def check_activity(di, base, system_user_id, statuses):
    entries = await di.mcp_access.connections(base, "system", system_user_id)
    assert len(entries) == 1
    assert entries[0].grant.methods == ["calendar.list"]
    assert entries[0].connected
    assert ("GET", RESOURCE_PATH, 401) not in statuses
    assert ("POST", RESOURCE_PATH, 403) not in statuses
    assert ("POST", OAUTH_PATH + "/token", 200) in statuses


async def clean_profile(home, name, di, base, system_user_id):
    binary = CLIENTS[name].binary
    await disconnect(di, base, system_user_id)
    async with client_process(home, binary, "mcp", "logout", "linnex") as logout:
        await asyncio.wait_for(logout.communicate(), 30)


async def disconnect(di, base, system_user_id):
    for entry in await di.mcp_access.connections(base, "system", system_user_id):
        await di.mcp_access.disconnect(base, "system", system_user_id, entry.grant_id)
