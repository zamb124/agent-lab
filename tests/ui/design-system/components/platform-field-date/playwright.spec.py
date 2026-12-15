"""Playwright L2 visual documentation for platform-field-date."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-field-date",
    variant="default",
    doc_slug="platform-field-date",
    title="Поле даты",
    title_en="Date field",
    description="Поле хранит дату в указанном формате.",
    description_en="The field uses a specific date format.",
)
@pytest.mark.asyncio
async def test_platform_field_date_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-field-date", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Поле даты",
        page=ui_kit_page.page,
        label_en="Date field",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте порядок дня и месяца",
        page=ui_kit_page.page,
        label_en="Check the day and month order",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
