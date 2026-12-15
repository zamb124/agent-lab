"""Playwright L2 visual documentation for platform-mini-bar-chart."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-mini-bar-chart",
    variant="default",
    doc_slug="platform-mini-bar-chart",
    title="Мини-график столбцов",
    title_en="Small bar chart",
    description="Высота столбцов помогает сравнивать значения.",
    description_en="Bar heights make differences in value visible.",
)
@pytest.mark.asyncio
async def test_platform_mini_bar_chart_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-mini-bar-chart", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Мини-график столбцов",
        page=ui_kit_page.page,
        label_en="Small bar chart",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите самый высокий столбец",
        page=ui_kit_page.page,
        label_en="Identify the tallest bar",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
