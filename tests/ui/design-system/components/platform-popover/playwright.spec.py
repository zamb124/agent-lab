"""Playwright L2 visual documentation for platform-popover."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-popover",
    variant="default",
    doc_slug="platform-popover",
    title="Всплывающая подсказка",
    title_en="Context panel",
    description="Дополнительные команды появляются рядом с выбранным элементом.",
    description_en="Extra actions appear beside the selected item.",
)
@pytest.mark.asyncio
async def test_platform_popover_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-popover", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Всплывающая подсказка",
        page=ui_kit_page.page,
        label_en="Context panel",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите связанную с элементом панель",
        page=ui_kit_page.page,
        label_en="Locate the panel next to the item",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
