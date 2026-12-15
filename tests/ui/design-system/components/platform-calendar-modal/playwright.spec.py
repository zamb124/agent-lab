"""Playwright L2 visual documentation for platform-calendar-modal."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-calendar-modal",
    variant="default",
    doc_slug="platform-calendar-modal",
    title="Календарь",
    title_en="Calendar",
    description="В календаре можно сверить встречи на выбранную дату.",
    description_en="The calendar shows meetings for the selected date.",
)
@pytest.mark.asyncio
async def test_platform_calendar_modal_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-calendar-modal", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Календарь",
        page=ui_kit_page.page,
        label_en="Calendar",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте выбранный день",
        page=ui_kit_page.page,
        label_en="Check the selected day",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
