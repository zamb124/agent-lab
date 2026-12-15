"""Playwright L2 visual documentation for platform-menu."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-menu",
    variant="default",
    doc_slug="platform-menu",
    title="Выпадающее меню",
    title_en="Action menu",
    description="Меню рядом с объектом содержит доступные для него команды.",
    description_en="The menu beside an item lists its available actions.",
)
@pytest.mark.asyncio
async def test_platform_menu_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-menu", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Выпадающее меню",
        page=ui_kit_page.page,
        label_en="Action menu",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите команду в списке",
        page=ui_kit_page.page,
        label_en="Locate a menu command",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
