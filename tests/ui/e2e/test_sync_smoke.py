"""Дымовой E2E: Sync UI с реального HTTP (sync_service + sync_worker)."""

from __future__ import annotations

import pytest
from playwright.async_api import Page

from tests.ui.harness import AppUI


@pytest.mark.asyncio
@pytest.mark.e2e
async def test_sync_chat_shell(
    sync_ui: AppUI,
    ui_page_system: Page,
) -> None:
    await sync_ui.open(ui_page_system)
    await sync_ui.expect_shell(ui_page_system)
