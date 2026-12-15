"""Playwright L2 visual documentation for platform-switch."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-switch",
    variant="default",
    doc_slug="platform-switch",
    title="Тумблер",
    title_en="Switch",
    description="Переключатель включает или отключает настройку.",
    description_en="A switch turns a setting on or off.",
)
@pytest.mark.asyncio
async def test_platform_switch_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-switch", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Тумблер",
        page=ui_kit_page.page,
        label_en="Switch",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте положение переключателя",
        page=ui_kit_page.page,
        label_en="Check the switch position",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
