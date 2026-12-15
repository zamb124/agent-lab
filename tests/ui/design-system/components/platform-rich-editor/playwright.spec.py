"""Playwright L2 visual documentation for platform-rich-editor."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-rich-editor",
    variant="default",
    doc_slug="platform-rich-editor",
    title="Визуальный редактор",
    title_en="Rich text editor",
    description="Выделите текст перед изменением его оформления.",
    description_en="Select text before changing its formatting.",
)
@pytest.mark.asyncio
async def test_platform_rich_editor_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-rich-editor", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Визуальный редактор",
        page=ui_kit_page.page,
        label_en="Rich text editor",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите команды форматирования",
        page=ui_kit_page.page,
        label_en="Locate formatting controls",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
