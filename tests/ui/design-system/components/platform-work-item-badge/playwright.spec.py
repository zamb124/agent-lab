"""Playwright L2 visual documentation for platform-work-item-badge."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-work-item-badge",
    variant="default",
    doc_slug="platform-work-item-badge",
    title="Значок задачи",
    title_en="Task badge",
    description="Метка помогает узнать задачу в другой части приложения.",
    description_en="A badge identifies a task elsewhere in the app.",
)
@pytest.mark.asyncio
async def test_platform_work_item_badge_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-work-item-badge", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Значок задачи",
        page=ui_kit_page.page,
        label_en="Task badge",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Сверьте обозначение задачи",
        page=ui_kit_page.page,
        label_en="Check the task label",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
