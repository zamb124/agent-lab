"""Playwright L2 visual documentation for platform-mail-calendar-rail."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-mail-calendar-rail",
    variant="default",
    doc_slug="platform-mail-calendar-rail",
    title="Панель почты и календаря",
    title_en="Mail and calendar shortcuts",
    description="Боковая панель даёт доступ к письмам и встречам.",
    description_en="Use the side panel to access mail and meetings.",
)
@pytest.mark.asyncio
async def test_platform_mail_calendar_rail_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-mail-calendar-rail", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Панель почты и календаря",
        page=ui_kit_page.page,
        label_en="Mail and calendar shortcuts",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите значок календаря",
        page=ui_kit_page.page,
        label_en="Locate the calendar shortcut",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
