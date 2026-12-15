"""Playwright L2 visual documentation for platform-animated-number."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-animated-number",
    variant="default",
    doc_slug="platform-animated-number",
    title="Число с плавной анимацией",
    title_en="Animated number",
    description="При обновлении показателя цифры плавно меняются до нового значения.",
    description_en="The digits move from the previous reading to the new value.",
)
@pytest.mark.asyncio
async def test_platform_animated_number_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-animated-number", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Число с плавной анимацией",
        page=ui_kit_page.page,
        label_en="Animated number",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Считайте значение после обновления",
        page=ui_kit_page.page,
        label_en="Read the final value",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
