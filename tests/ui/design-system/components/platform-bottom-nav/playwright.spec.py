"""Playwright L2 visual documentation for platform-bottom-nav."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-bottom-nav",
    variant="default",
    doc_slug="platform-bottom-nav",
    title="Нижняя навигация на телефоне",
    title_en="Mobile navigation",
    description="Внизу экрана телефона расположены основные разделы приложения.",
    description_en="The main sections sit along the bottom edge of the phone screen.",
)
@pytest.mark.asyncio
async def test_platform_bottom_nav_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-bottom-nav", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Нижняя навигация на телефоне",
        page=ui_kit_page.page,
        label_en="Mobile navigation",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите активную вкладку",
        page=ui_kit_page.page,
        label_en="Find the selected tab",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
