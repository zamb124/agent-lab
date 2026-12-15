"""Playwright L2 visual documentation for platform-echarts-host."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-echarts-host",
    variant="default",
    doc_slug="platform-echarts-host",
    title="Графики и диаграммы",
    title_en="Charts",
    description="Подписи на диаграмме поясняют, какие данные она сравнивает.",
    description_en="Chart labels identify the values being compared.",
)
@pytest.mark.asyncio
async def test_platform_echarts_host_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-echarts-host", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Графики и диаграммы",
        page=ui_kit_page.page,
        label_en="Charts",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сопоставьте значения на диаграмме",
        page=ui_kit_page.page,
        label_en="Compare the plotted values",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
