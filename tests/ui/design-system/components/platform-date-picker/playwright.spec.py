"""Playwright L2 visual documentation for platform-date-picker."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-date-picker",
    variant="default",
    doc_slug="platform-date-picker",
    title="Выбор даты",
    title_en="Date picker",
    description="Выбор даты начинается с месяца и года.",
    description_en="Start with the month and year before choosing a day.",
)
@pytest.mark.asyncio
async def test_platform_date_picker_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-date-picker", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Выбор даты",
        page=ui_kit_page.page,
        label_en="Date picker",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите выбранное число",
        page=ui_kit_page.page,
        label_en="Locate the selected date",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
