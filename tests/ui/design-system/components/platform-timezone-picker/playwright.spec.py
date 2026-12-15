"""Playwright L2 visual documentation for platform-timezone-picker."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-timezone-picker",
    variant="default",
    doc_slug="platform-timezone-picker",
    title="Выбор часового пояса",
    title_en="Time zone picker",
    description="От часового пояса зависит время встреч и запусков по расписанию.",
    description_en="The time zone affects meetings and scheduled runs.",
)
@pytest.mark.asyncio
async def test_platform_timezone_picker_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-timezone-picker", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Выбор часового пояса",
        page=ui_kit_page.page,
        label_en="Time zone picker",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите часовой пояс по городу",
        page=ui_kit_page.page,
        label_en="Find a time zone by city",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
