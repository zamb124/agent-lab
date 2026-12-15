"""Playwright L2 visual documentation for platform-confirm-modal."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-confirm-modal",
    variant="default",
    doc_slug="platform-confirm-modal",
    title="Окно подтверждения",
    title_en="Confirmation dialog",
    description="Перед подтверждением прочитайте, к какому объекту относится действие.",
    description_en="Read the dialog to check which item the action affects.",
)
@pytest.mark.asyncio
async def test_platform_confirm_modal_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-confirm-modal", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Окно подтверждения",
        page=ui_kit_page.page,
        label_en="Confirmation dialog",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.load("platform-confirm-modal", "prompt")
    await ui_kit_page.wait_rendered()
    address = root.locator("input")
    await address.fill("https://example.org/")
    assert await address.input_value() == "https://example.org/"
    assert await root.evaluate("el => el.inputValue") == "https://example.org/"
    await component_doc.step(
        "Найдите кнопку отмены",
        page=ui_kit_page.page,
        label_en="Locate the cancel button",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
