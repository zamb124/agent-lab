"""Playwright L2 visual documentation for platform-sidebar-namespace-select."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-sidebar-namespace-select",
    variant="default",
    doc_slug="platform-sidebar-namespace-select",
    title="Выбор пространства",
    title_en="Space selector",
    description="Перед изменениями проверьте, в каком пространстве работаете.",
    description_en="Verify the current space before making changes.",
)
@pytest.mark.asyncio
async def test_platform_sidebar_namespace_select_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-sidebar-namespace-select", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Выбор пространства",
        page=ui_kit_page.page,
        label_en="Space selector",
        screenshot_name="default-visible",
        focus=None,
    )
    await root.locator("button[data-namespace]").click()
    await root.locator('button[data-menu-item="design"]').wait_for(state="visible")
    await component_doc.step(
        "Выберите пространство или введите название",
        page=ui_kit_page.page,
        label_en="Choose a workspace or type its name",
        screenshot_name="default-verified",
        full_page=False,
        focus=None,
    )
