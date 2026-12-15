"""Playwright L2 visual documentation for platform-field-enum."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-field-enum",
    variant="default",
    doc_slug="platform-field-enum",
    title="Поле выбора из списка",
    title_en="Choice field",
    description="Значение выбирают из заранее заданного набора.",
    description_en="Choose a value from the available options.",
)
@pytest.mark.asyncio
async def test_platform_field_enum_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-field-enum", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Поле выбора из списка",
        page=ui_kit_page.page,
        label_en="Choice field",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте выбранный вариант",
        page=ui_kit_page.page,
        label_en="Verify the selected option",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
