"""Playwright L2 visual documentation for platform-map."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-map",
    variant="default",
    doc_slug="platform-map",
    title="Карта",
    title_en="Map",
    description="Карта помогает уточнить расположение объекта.",
    description_en="Use the map to check a location.",
)
@pytest.mark.asyncio
async def test_platform_map_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-map", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Карта",
        page=ui_kit_page.page,
        label_en="Map",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сверьте положение точки",
        page=ui_kit_page.page,
        label_en="Check the position on the map",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
