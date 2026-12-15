"""Playwright L2 visual documentation for platform-work-item-preview."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-work-item-preview",
    variant="default",
    doc_slug="platform-work-item-preview",
    title="Превью задачи",
    title_en="Task preview",
    description="Краткий просмотр помогает выбрать задачу, прежде чем открыть её целиком.",
    description_en="A preview helps you choose a task before opening its full details.",
)
@pytest.mark.asyncio
async def test_platform_work_item_preview_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-work-item-preview", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Превью задачи",
        page=ui_kit_page.page,
        label_en="Task preview",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Прочитайте краткое описание",
        page=ui_kit_page.page,
        label_en="Read the short description",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
