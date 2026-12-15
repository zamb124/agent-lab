"""Playwright L2 visual documentation for platform-field-object."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-field-object",
    variant="default",
    doc_slug="platform-field-object",
    title="Поле объекта",
    title_en="Object field",
    description="Несколько вложенных настроек образуют одно составное значение.",
    description_en="Related settings form a single structured value.",
)
@pytest.mark.asyncio
async def test_platform_field_object_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-field-object", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Поле объекта",
        page=ui_kit_page.page,
        label_en="Object field",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сопоставьте вложенные поля",
        page=ui_kit_page.page,
        label_en="Review the nested fields",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
