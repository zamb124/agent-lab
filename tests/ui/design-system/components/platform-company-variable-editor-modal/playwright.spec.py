"""Playwright L2 visual documentation for platform-company-variable-editor-modal."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-company-variable-editor-modal",
    variant="default",
    doc_slug="platform-company-variable-editor-modal",
    title="Редактор переменной компании",
    title_en="Company variable editor",
    description="Имя переменной связывает настройку компании со сценариями, которые её используют.",
    description_en="Workflows refer to a company setting by its variable name.",
)
@pytest.mark.asyncio
async def test_platform_company_variable_editor_modal_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-company-variable-editor-modal", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Редактор переменной компании",
        page=ui_kit_page.page,
        label_en="Company variable editor",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сверьте имя и значение",
        page=ui_kit_page.page,
        label_en="Check the name and value",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
