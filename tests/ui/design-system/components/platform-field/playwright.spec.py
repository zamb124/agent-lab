"""Playwright L2 visual documentation for platform-field."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-field",
    variant="default",
    doc_slug="platform-field",
    title="Поле ввода",
    title_en="Form field",
    description="Подпись поясняет, какое значение нужно ввести.",
    description_en="The field label tells you what to enter.",
)
@pytest.mark.asyncio
async def test_platform_field_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-field", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    control = root.locator("input")
    await control.fill("Linnex")
    assert await control.input_value() == "Linnex"
    assert await root.get_by_text("Name", exact=True).is_visible()
    await component_doc.step(
        "Поле ввода",
        page=ui_kit_page.page,
        label_en="Form field",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.load("platform-field", "error")
    await ui_kit_page.wait_rendered()
    root = ui_kit_page.root_locator
    assert await root.get_by_role("alert").inner_text() == "Check the address"
    await component_doc.step(
        "Сверьте значение с подписью",
        page=ui_kit_page.page,
        label_en="Check the value against the label",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
