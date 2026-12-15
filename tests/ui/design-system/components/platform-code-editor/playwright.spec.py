"""Playwright L2 visual documentation for platform-code-editor."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-code-editor",
    variant="default",
    doc_slug="platform-code-editor",
    title="Редактор кода",
    title_en="Code editor",
    description="Подсветка помогает отличить строки и команды от остального кода.",
    description_en="Syntax highlighting distinguishes commands and strings in the code.",
)
@pytest.mark.asyncio
async def test_platform_code_editor_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-code-editor", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Редактор кода",
        page=ui_kit_page.page,
        label_en="Code editor",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сравните выделение частей кода",
        page=ui_kit_page.page,
        label_en="Compare syntax colors",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
