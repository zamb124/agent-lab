"""Playwright L2 visual documentation for platform-variable-value-editor."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-variable-value-editor",
    variant="default",
    doc_slug="platform-variable-value-editor",
    title="Редактор значения переменной",
    title_en="Variable value",
    description="Редактор позволяет изменить значение существующей переменной.",
    description_en="Edit the current value of an existing variable.",
)
@pytest.mark.asyncio
async def test_platform_variable_value_editor_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-variable-value-editor", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Редактор значения переменной",
        page=ui_kit_page.page,
        label_en="Variable value",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сверьте новое значение перед сохранением",
        page=ui_kit_page.page,
        label_en="Review the new value before saving",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
