"""Playwright L2 visual documentation for platform-sidebar."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-sidebar",
    variant="default",
    doc_slug="platform-sidebar",
    title="Боковая панель",
    title_en="Sidebar",
    description="Сбоку от рабочей области перечислены доступные разделы.",
    description_en="Available sections appear beside the workspace.",
)
@pytest.mark.asyncio
async def test_platform_sidebar_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-sidebar", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Боковая панель",
        page=ui_kit_page.page,
        label_en="Sidebar",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сравните пункты навигации",
        page=ui_kit_page.page,
        label_en="Compare navigation items",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
