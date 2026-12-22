"""Дымовые E2E: shell каждого Lit-SPA при поднятых session-сервисах."""

from __future__ import annotations

import re

import pytest
from playwright.async_api import Page, expect

from tests.ui.harness import AppUI


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_rag_shell_loads(rag_ui: AppUI, ui_page_system: Page) -> None:
    await rag_ui.open(ui_page_system)
    await rag_ui.expect_shell(ui_page_system)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_networkle_shell_loads(networkle_ui: AppUI, ui_page_system: Page) -> None:
    await networkle_ui.open(ui_page_system)
    await networkle_ui.expect_shell(ui_page_system)


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_networkle_settings_hub_loads(networkle_ui: AppUI, ui_page_system: Page) -> None:
    await ui_page_system.goto(f"{networkle_ui.origin}/networkle/settings", wait_until="domcontentloaded")
    await expect(ui_page_system.locator("networkle-app")).to_be_visible(timeout=30000)
    hub = ui_page_system.locator("networkle-settings-hub-page")
    await expect(hub).to_be_visible(timeout=30000)
    await expect(
        hub.get_by_text(re.compile("Настройки NetWorkle|NetWorkle settings"))
    ).to_be_visible(timeout=30000)
    await expect(
        hub.get_by_text(re.compile("Шаблоны пространств|Namespace templates"))
    ).to_be_visible(timeout=30000)
    await expect(hub.get_by_text(re.compile("Пространства|Namespaces"))).to_be_visible(
        timeout=30000
    )


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_frontend_shell_loads(frontend_ui: AppUI, ui_page_system: Page) -> None:
    await frontend_ui.open(ui_page_system)
    await frontend_ui.expect_shell(ui_page_system)
