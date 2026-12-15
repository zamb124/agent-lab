"""Playwright L2 visual documentation for platform-work-item-board."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-work-item-board",
    variant="default",
    doc_slug="platform-work-item-board",
    title="Доска задач",
    title_en="Task board",
    description="Колонки доски группируют задачи по этапам работы.",
    description_en="Board columns group tasks by stage.",
)
@pytest.mark.asyncio
async def test_platform_work_item_board_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-work-item-board", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Доска задач",
        page=ui_kit_page.page,
        label_en="Task board",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Найдите этап по заголовку колонки",
        page=ui_kit_page.page,
        label_en="Identify a stage by its column heading",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
