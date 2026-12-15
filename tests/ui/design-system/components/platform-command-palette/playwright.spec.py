"""Playwright L2 visual documentation for platform-command-palette."""

from __future__ import annotations

import pytest
from playwright.async_api import expect

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-command-palette",
    variant="default",
    doc_slug="platform-command-palette",
    title="Командная строка (Ctrl+K)",
    title_en="Command palette",
    description="Откройте список команд сочетанием Ctrl+K и начните вводить название действия.",
    description_en="Press Ctrl+K and start typing an action name to find a command.",
)
@pytest.mark.asyncio
async def test_platform_command_palette_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-command-palette", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await expect(root.get_by_role("option")).to_have_count(3)
    await component_doc.step(
        "Командная строка (Ctrl+K)",
        page=ui_kit_page.page,
        label_en="Command palette",
        screenshot_name="default-visible",
        focus=None,
    )
    await root.locator("input").fill("док")
    await expect(root.get_by_role("option")).to_have_text(["Документы"])
    await component_doc.step(
        "Найдите команду по названию",
        page=ui_kit_page.page,
        label_en="Find a command by name",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
