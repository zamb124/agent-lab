"""Playwright L2 visual documentation for platform-palette-color-picker."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-palette-color-picker",
    variant="default",
    doc_slug="platform-palette-color-picker",
    title="Выбор цвета",
    title_en="Color picker",
    description="Палитра предлагает цвета для оформления элемента.",
    description_en="Use a palette to choose an item color.",
)
@pytest.mark.asyncio
async def test_platform_palette_color_picker_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-palette-color-picker", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Выбор цвета",
        page=ui_kit_page.page,
        label_en="Color picker",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сравните образцы цветов",
        page=ui_kit_page.page,
        label_en="Compare color swatches",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
