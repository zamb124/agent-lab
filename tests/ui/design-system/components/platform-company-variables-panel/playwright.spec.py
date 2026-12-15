"""Playwright L2 visual documentation for platform-company-variables-panel."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-company-variables-panel",
    variant="default",
    doc_slug="platform-company-variables-panel",
    title="Список переменных компании",
    title_en="Company variables",
    description="Список помогает проверить, какие настройки уже заданы для компании.",
    description_en="The list shows which settings already exist for the company.",
)
@pytest.mark.asyncio
async def test_platform_company_variables_panel_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-company-variables-panel", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Список переменных компании",
        page=ui_kit_page.page,
        label_en="Company variables",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите переменную по ключу",
        page=ui_kit_page.page,
        label_en="Look up a variable by key",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
