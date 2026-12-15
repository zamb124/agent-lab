"""Playwright L2 visual documentation for platform-work-item-detail."""

from __future__ import annotations

import pytest

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-work-item-detail",
    variant="default",
    doc_slug="platform-work-item-detail",
    title="Карточка задачи",
    title_en="Task details",
    description="В карточке собраны описание задачи и сведения о её выполнении.",
    description_en="The task card contains instructions and progress details.",
)
@pytest.mark.asyncio
async def test_platform_work_item_detail_default_gallery(
    ui_kit_page,
    component_doc: ComponentDocRecorder,
) -> None:
    await ui_kit_page.load("platform-work-item-detail", "default")
    root = ui_kit_page.root_locator
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Карточка задачи",
        page=ui_kit_page.page,
        label_en="Task details",
        screenshot_name="default-visible",
        focus=None,
    )
    await ui_kit_page.wait_rendered()
    await component_doc.step(
        "Проверьте статус в карточке",
        page=ui_kit_page.page,
        label_en="Check the status on the card",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
