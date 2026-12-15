"""Playwright L2 visual documentation for platform-field-shell."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-field-shell",
    variant="default",
    doc_slug="platform-field-shell",
    title="Каркас поля формы",
    title_en="Field layout",
    description="Подпись и подсказка объясняют, как заполнить поле.",
    description_en="The label and hint explain what the field expects.",
)
@pytest.mark.asyncio
async def test_platform_field_shell_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-field-shell", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Каркас поля формы",
        page=ui_kit_page.page,
        label_en="Field layout",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите подсказку рядом с полем",
        page=ui_kit_page.page,
        label_en="Find the field hint",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
