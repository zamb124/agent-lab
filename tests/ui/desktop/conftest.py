"""Общие фикстуры desktop E2E: окно companion против настоящего `linnex-core`."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

import pytest_asyncio
from playwright.async_api import Page, ViewportSize

from tests.ui.desktop.harness import (
    CoreDriver,
    DesktopBridge,
    browser_login_approver,
    cleanup_mock_workspace,
    make_mock_workspace,
)
from tests.ui.harness import AppUI

_WINDOW = ViewportSize(width=1100, height=760)


@pytest_asyncio.fixture
async def desktop(
    ui_page_system: Page, frontend_ui: AppUI, tmp_path: Path
) -> AsyncIterator[DesktopBridge]:
    """Окно с мостом к настоящему ядру и temp-папкой пользователя."""
    workspace = make_mock_workspace()
    driver = await CoreDriver.start(tmp_path)
    bridge = DesktopBridge(
        ui_page_system,
        driver,
        host=frontend_ui.origin,
        workspace=workspace,
        approve_login=browser_login_approver(ui_page_system),
    )
    await ui_page_system.set_viewport_size(_WINDOW)
    try:
        yield bridge
    finally:
        await driver.close()
        cleanup_mock_workspace(workspace)
