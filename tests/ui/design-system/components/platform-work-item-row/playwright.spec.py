"""Playwright L2 visual documentation for platform-work-item-row."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-work-item-row",
    variant="default",
    doc_slug="platform-work-item-row",
    title="Строка задачи",
    title_en="Task row",
    description="В списке каждая строка содержит сведения об одной задаче.",
    description_en="Each row in the list summarizes one task.",
)
@pytest.mark.asyncio
async def test_platform_work_item_row_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-work-item-row", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Строка задачи",
        page=ui_kit_page.page,
        label_en="Task row",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите задачу по заголовку",
        page=ui_kit_page.page,
        label_en="Find a task by title",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
