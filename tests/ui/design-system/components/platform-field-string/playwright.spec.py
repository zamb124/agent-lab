"""Playwright L2 visual documentation for platform-field-string."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-field-string",
    variant="default",
    doc_slug="platform-field-string",
    title="Текстовое поле",
    title_en="Single-line text",
    description="Для короткого названия или кода достаточно одной строки.",
    description_en="Use a single line for a short name or code.",
)
@pytest.mark.asyncio
async def test_platform_field_string_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-field-string", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Текстовое поле",
        page=ui_kit_page.page,
        label_en="Single-line text",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте введённую строку",
        page=ui_kit_page.page,
        label_en="Check the entered text",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
