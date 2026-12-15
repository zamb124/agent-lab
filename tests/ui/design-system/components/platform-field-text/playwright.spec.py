"""Playwright L2 visual documentation for platform-field-text."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-field-text",
    variant="default",
    doc_slug="platform-field-text",
    title="Многострочное текстовое поле",
    title_en="Multiline text",
    description="В описании или комментарии можно разделить текст на абзацы.",
    description_en="Use paragraph breaks in a description or comment.",
)
@pytest.mark.asyncio
async def test_platform_field_text_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-field-text", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Многострочное текстовое поле",
        page=ui_kit_page.page,
        label_en="Multiline text",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте переносы строк",
        page=ui_kit_page.page,
        label_en="Review line breaks",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
