"""Playwright L2 visual documentation for platform-sparkline."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-sparkline",
    variant="default",
    doc_slug="platform-sparkline",
    title="График-линия тренда",
    title_en="Trend line",
    description="Компактный график показывает направление изменения показателя.",
    description_en="A small chart shows how a value changes over time.",
)
@pytest.mark.asyncio
async def test_platform_sparkline_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-sparkline", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "График-линия тренда",
        page=ui_kit_page.page,
        label_en="Trend line",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сравните начало и конец линии",
        page=ui_kit_page.page,
        label_en="Compare the start and end points",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
