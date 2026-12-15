"""Playwright L2 visual documentation for platform-button."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-button",
    variant="default",
    doc_slug="platform-button",
    title="Кнопка",
    title_en="Button",
    description="По подписи на кнопке можно понять, что произойдёт после нажатия.",
    description_en="The label describes what the button will do.",
)
@pytest.mark.asyncio
async def test_platform_button_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-button", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Кнопка",
        page=ui_kit_page.page,
        label_en="Button",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сравните подписи и цвет кнопок",
        page=ui_kit_page.page,
        label_en="Compare button labels and colors",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
