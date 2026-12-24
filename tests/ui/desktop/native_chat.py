"""Настоящее окно Desktop и вход в чат установленного агента через Rust-клиент."""

import asyncio
from pathlib import Path

import pytest
from playwright.async_api import Page

from core.types import JsonObject
from tests.ui.desktop.harness import CoreDriver, browser_login_approver
from tests.ui.desktop.native import NativeApp, start_native_app

CHAT_CLIENTS = (pytest.param("web", marks=pytest.mark.web_only), "desktop")

FIND = """
    function find(root, selector) {
        const match = root.querySelector(selector);
        if (match) return match;
        for (const el of root.querySelectorAll('*')) {
            if (!el.shadowRoot) continue;
            const child = find(el.shadowRoot, selector);
            if (child) return child;
        }
        return null;
    }
"""


async def open_native_chat(
    origin: str, page: Page, name: str, tmp_path: Path, port: int,
) -> NativeApp:
    home = tmp_path / "native-config"
    home.mkdir()
    core = await CoreDriver.start(home, origin=origin)
    approve = browser_login_approver(page)

    async def approve_device(message: JsonObject) -> None:
        link = message["open_url"]
        assert isinstance(link, str)
        await approve(link)

    try:
        _ = await core.call(
            {"op": "login", "host": origin, "device_name": name, "timeout_secs": 45},
            approve_device,
        )
    finally:
        await core.close()

    app = await start_native_app(origin, tmp_path, port=port)
    try:
        async with asyncio.timeout(75):
            while not await app.driver.execute("""
                const root = document.querySelector('companion-shell')?.shadowRoot;
                if (!root) return false;
                // The picker replaces the chat toolbar on the next Lit render.
                const toggle = root.querySelector('.agent-switch');
                if (toggle) {
                    toggle.click();
                    return false;
                }
                const row = Array.from(root.querySelectorAll('button.agent'))
                    .find(el => el.querySelector('.name').textContent === arguments[0]);
                if (!row) return false;
                row.click();
                return true;
            """, [name]):
                await asyncio.sleep(0.25)
        return app
    except BaseException:
        await app.close()
        raise


async def send_native_message(app: NativeApp, content: str) -> None:
    await app.focus_window()
    async with asyncio.timeout(75):
        while not await app.driver.execute(FIND + """
            const input = find(document, 'textarea[data-canon="composer"]');
            if (!input) return false;
            input.value = arguments[0];
            input.dispatchEvent(new Event('input', {bubbles: true}));
            return true;
        """, [content]):
            await asyncio.sleep(0.25)
        while not await app.driver.execute(FIND + """
            const send = find(document, 'button.send:enabled');
            if (!send) return false;
            send.click();
            return true;
        """):
            await asyncio.sleep(0.25)
