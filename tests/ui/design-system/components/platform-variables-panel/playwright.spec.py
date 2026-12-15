"""Playwright L2 visual documentation for platform-variables-panel."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-variables-panel",
    variant="default",
    doc_slug="platform-variables-panel",
    title="Панель переменных",
    title_en="Variables",
    description="Список помогает найти переменные, доступные для настройки.",
    description_en="The list shows the variables available for configuration.",
)
@pytest.mark.asyncio
async def test_platform_variables_panel_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-variables-panel", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Панель переменных",
        page=ui_kit_page.page,
        label_en="Variables",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите переменную по имени",
        page=ui_kit_page.page,
        label_en="Find a variable by name",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
