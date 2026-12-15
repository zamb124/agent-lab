"""Playwright L2 visual documentation for platform-field-boolean."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-field-boolean",
    variant="default",
    doc_slug="platform-field-boolean",
    title="Переключатель «да/нет»",
    title_en="Yes or no field",
    description="Переключатель задаёт одно из двух значений.",
    description_en="The toggle represents one of two possible values.",
)
@pytest.mark.asyncio
async def test_platform_field_boolean_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-field-boolean", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Переключатель «да/нет»",
        page=ui_kit_page.page,
        label_en="Yes or no field",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Определите текущее состояние",
        page=ui_kit_page.page,
        label_en="Identify the current setting",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
