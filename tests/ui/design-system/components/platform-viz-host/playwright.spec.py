"""Playwright L2 visual documentation for platform-viz-host."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-viz-host",
    variant="default",
    doc_slug="platform-viz-host",
    title="Визуализации данных",
    title_en="Data visualization",
    description="Представление данных помогает увидеть различия между значениями.",
    description_en="A visual comparison highlights differences between values.",
)
@pytest.mark.asyncio
async def test_platform_viz_host_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-viz-host", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Визуализации данных",
        page=ui_kit_page.page,
        label_en="Data visualization",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сопоставьте подписи и данные",
        page=ui_kit_page.page,
        label_en="Match labels to data",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
