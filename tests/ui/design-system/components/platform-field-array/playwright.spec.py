"""Playwright L2 visual documentation for platform-field-array."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-field-array",
    variant="default",
    doc_slug="platform-field-array",
    title="Поле-список",
    title_en="List field",
    description="В одном поле можно указать несколько значений по порядку.",
    description_en="A list field holds several values in order.",
)
@pytest.mark.asyncio
async def test_platform_field_array_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-field-array", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Поле-список",
        page=ui_kit_page.page,
        label_en="List field",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте порядок элементов",
        page=ui_kit_page.page,
        label_en="Review the item order",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
