"""Opt-in native window, real device handoff and registered CLIs. Run in a disposable profile."""

import asyncio
import json
import secrets
import shutil
import socket
import tomllib
from pathlib import Path

import httpx
import pytest

from core.identity.mcp_access import grant_reference
from core.identity.mcp_clients import CLIENTS, OAUTH_PATH, RESOURCE_PATH
from core.identity.pkce import pkce_challenge_s256
from tests.fixtures.shared_setup import exclusive_slot
from tests.sdk.codex_client import configure_codex, serve_platform
from tests.sdk.oauth_client import (
    approve_calendar,
    clean_profile,
    prepare_keychain,
    verify_catalog,
)
from tests.ui.desktop.native import start_native_app


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.parametrize(
    "client,filename,section,transport",
    [
        ("OpenCode", "opencode.json*", "mcp", "remote"),
        ("Codex", "config.toml", "mcp_servers", None),
        ("Claude Code", ".claude.json", "mcpServers", "http"),
        ("GitHub Copilot", "mcp-config.json", "mcpServers", "http"),
    ],
)
@pytest.mark.timeout(900)
async def test_one_click_registers_client(
    app,
    frontend_app,
    auth_token_system,
    system_user_id,
    di,
    tmp_path: Path,
    unused_tcp_port: int,
    client,
    filename,
    section,
    transport,
):
    home = tmp_path / "native-config"
    bin_dir = home / ".local/bin"
    bin_dir.mkdir(parents=True)
    name = CLIENTS[client].binary
    if name == "claude":
        await asyncio.to_thread(prepare_keychain, home)
    if name == "codex":
        configure_codex(home / ".codex")
    binary = shutil.which(name)
    assert binary, f"Install {name} before running the native pilot"
    (bin_dir / name).symlink_to(Path(binary).resolve())
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
        consent = asyncio.Queue()
        async with (
            exclusive_slot("desktop-e2e"),
            serve_platform(app, frontend_app, sock, consent_requests=consent) as statuses,
        ):
            async with httpx.AsyncClient(base_url=origin, trust_env=False, timeout=45) as session:
                verifier = secrets.token_urlsafe(48)
                approved = await session.post(
                    "/frontend/api/desktop-auth/approve",
                    headers={"Authorization": "Bearer " + auth_token_system},
                    json={
                        "handoff_state": secrets.token_urlsafe(24),
                        "code_challenge": pkce_challenge_s256(verifier),
                        "device_name": "Desktop integration test",
                        "callback_port": unused_tcp_port,
                    },
                )
                assert approved.status_code == 200
                exchanged = await session.post(
                    "/frontend/api/desktop-auth/exchange",
                    json={
                        "handoff_code": approved.json()["handoff_code"],
                        "code_verifier": verifier,
                    },
                )
                assert exchanged.status_code == 200
            credentials = home / "credentials.json"
            credentials.touch(mode=0o600)
            credentials.write_text(json.dumps({"host": origin, "account": exchanged.json()}))
            try:
                window = await start_native_app(origin, tmp_path, port=unused_tcp_port)
                try:
                    selector = f'[data-mcp-client="{client}"]:enabled'

                    async def click_client():
                        async with asyncio.timeout(90):
                            while not await window.driver.execute(
                                """
                                const root = document.querySelector('companion-shell')?.shadowRoot;
                                const button = root?.querySelector(arguments[0]);
                                if (!button?.offsetWidth) return false;
                                const row = root.querySelector('.connections');
                                const controls = [...row.querySelectorAll('button')];
                                if (!controls.every(control => {
                                    const icon = control.querySelector('img');
                                    return icon?.complete && icon.naturalWidth > 0;
                                })) return false;
                                if (!controls.every(control => control.getAttribute('aria-label') &&
                                    control.offsetHeight >= 32 && control.querySelector('img').alt === '')) {
                                    throw new Error('Missing client label, icon or hit target');
                                }
                                if (row.scrollWidth > row.clientWidth || !row.querySelector('[data-action="manage-mcp"]')) {
                                    throw new Error('Incomplete connection toolbar');
                                }
                                button.querySelector('img').click();
                                return true;
                                """,
                                [selector],
                            ):
                                await asyncio.sleep(0.25)

                    async def wait_for_notice() -> str:
                        window.bring_to_front()
                        while True:
                            notice = await window.driver.execute(
                                """
                                const root = document.querySelector('companion-shell')?.shadowRoot;
                                if (!root?.querySelector(arguments[0])) return null;
                                const notice = root.querySelector('.notice');
                                return notice?.offsetWidth ? notice.textContent : null;
                                """,
                                [selector],
                            )
                            if isinstance(notice, str) and notice:
                                break
                            await asyncio.sleep(0.25)
                        assert client in notice
                        assert ("/mcp auth linnex" if name == "copilot" else "linnex_help") in notice
                        return notice

                    async def connection_state():
                        async with httpx.AsyncClient(base_url=origin, trust_env=False, timeout=45) as device:
                            key = exchanged.json()["api_key"]
                            headers = {"Authorization": "Bearer " + key}
                            path = OAUTH_PATH + "/connections"
                            response = await device.get(path + "?view=status", headers=headers)
                            assert response.status_code == 200
                            assert "no-store" in response.headers["cache-control"]
                            assert (await device.get(path, headers=headers)).status_code == 403
                            return response.json()

                    assert await connection_state() == {}
                    await click_client()
                    if name == "copilot":
                        # Login starts inside Copilot. Registration alone must not create
                        # a grant, even when the user clicks the same icon a second time.
                        async with asyncio.timeout(240):
                            config_file = home / ".copilot" / filename
                            await wait_for_notice()
                            contents = config_file.read_bytes()
                            assert json.loads(contents) == {
                                section: {"linnex": {
                                    "url": origin + RESOURCE_PATH, "type": transport, "tools": ["*"],
                                }},
                            }
                            await click_client()
                            await wait_for_notice()
                            assert config_file.read_bytes() == contents
                            assert consent.empty()
                            assert await connection_state() == {}
                        return
                    # Observe the real browser launch from the CLI. Follow the same
                    # request with this test company's session, never the host browser's.
                    try:
                        async with asyncio.timeout(240):
                            query = await consent.get()
                            await approve_calendar(
                                origin,
                                auth_token_system,
                                origin + OAUTH_PATH + "/authorize?" + query,
                                statuses,
                            )
                            # The user finishes consent in a browser. Only the visible
                            # result and the real client's catalog matter here. Keyboard
                            # focus can legitimately remain with that browser.
                            await wait_for_notice()
                            await verify_catalog(home, client, di, origin, system_user_id, statuses)
                            # The authenticated test browser followed the original URL too.
                            # Separate that same request from a new OAuth transaction.
                            while not consent.empty():
                                if consent.get_nowait() != query:
                                    raise AssertionError("Unexpected additional authorization request")
                            entries = await di.mcp_access.connections(origin, "system", system_user_id)
                            assert len(entries) == 1
                            ref = grant_reference(entries[0].grant_id)
                            assert await connection_state() == {ref: True}
                            settings = (home / "prefs.json").read_text()
                            assert json.loads(settings)["mcp_references"][name] == ref
                            assert entries[0].grant_id not in settings and exchanged.json()["api_key"] not in settings
                            await click_client()
                            async with asyncio.timeout(35):
                                notice = await wait_for_notice()
                                assert "каталог" in notice or "catalog" in notice
                            assert consent.empty(), f"{client} requested consent twice"
                            if name == "codex":
                                await di.mcp_access.disconnect(origin, "system", system_user_id, entries[0].grant_id)
                                assert await connection_state() == {}
                                await click_client()
                                renewed = await consent.get()
                                assert renewed != query
                                await approve_calendar(
                                    origin, auth_token_system, origin + OAUTH_PATH + "/authorize?" + renewed, statuses,
                                )
                                await wait_for_notice()
                                await verify_catalog(home, client, di, origin, system_user_id, statuses)
                                active = await connection_state()
                                assert ref not in active and list(active.values()) == [True]
                    except (TimeoutError, AssertionError) as exc:
                        raise AssertionError(
                            f"{client} did not finish sign-in. HTTP {statuses}"
                        ) from exc
                    finally:
                        await clean_profile(home, client, di, origin, system_user_id)
                    configs = [
                        path
                        for path in home.rglob(filename)
                        if path.is_file() and origin in path.read_text()
                    ]
                    assert len(configs) == 1
                    text = configs[0].read_text()
                    assert auth_token_system not in text and exchanged.json()["api_key"] not in text
                    config = tomllib.loads(text) if name == "codex" else json.loads(text)
                    expected = {"url": origin + RESOURCE_PATH}
                    if transport:
                        expected["type"] = transport
                    assert config[section]["linnex"] == expected
                finally:
                    await window.close()
            finally:
                credentials.unlink(missing_ok=True)
