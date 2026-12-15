"""Playwright L2 visual documentation for platform-island."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-island",
    variant="default",
    doc_slug="platform-island",
    title="Островок контента",
    title_en="Content panel",
    description="Общая рамка объединяет связанные элементы страницы.",
    description_en="A panel groups related items on a page.",
)
@pytest.mark.asyncio
async def test_platform_island_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-island", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Островок контента",
        page=ui_kit_page.page,
        label_en="Content panel",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Определите границы блока",
        page=ui_kit_page.page,
        label_en="Identify the group boundaries",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
