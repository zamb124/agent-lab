"""Playwright L2 visual documentation for platform-variable-input."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-variable-input",
    variant="default",
    doc_slug="platform-variable-input",
    title="Поле с переменными",
    title_en="Variable input",
    description="Вместо постоянного значения можно подставить переменную.",
    description_en="Use a variable when the value may change.",
)
@pytest.mark.asyncio
async def test_platform_variable_input_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-variable-input", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Поле с переменными",
        page=ui_kit_page.page,
        label_en="Variable input",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте имя переменной в поле",
        page=ui_kit_page.page,
        label_en="Check the variable name in the field",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
