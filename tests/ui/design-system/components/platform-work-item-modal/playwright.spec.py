"""Проверка связанной задачи на странице и в узком окне."""

from __future__ import annotations

import re

import pytest
from playwright.async_api import expect

from tests.ui.design_system_doc import ComponentDocRecorder


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-work-item-modal",
    variant="default",
    doc_slug="platform-work-item-modal",
    title="Связанная задача",
    title_en="Linked task",
    description="Проверьте срок поставки, сохранив открытой исходную страницу.",
    description_en="Check the delivery date without leaving the current page.",
)
@pytest.mark.asyncio
async def test_linked_task(ui_kit_page, component_doc: ComponentDocRecorder) -> None:
    await ui_kit_page.load("platform-work-item-modal", "default")
    await ui_kit_page.wait_rendered()
    root = ui_kit_page.root_locator.locator(".modal")
    await expect(root.locator(".title-block platform-field")).to_be_visible()
    await expect(root.locator(".inspector platform-spinner")).to_have_count(0)
    await expect(root.locator(".cm-content")).to_contain_text(re.compile("даты отгрузки|shipping dates"))
    await component_doc.step(
        "Связанная задача",
        page=ui_kit_page.page,
        label_en="Linked task",
        screenshot_name="linked-task",
        focus=None,
    )
    await ui_kit_page.page.set_viewport_size({"width": 390, "height": 844})
    await expect(root.locator('platform-field[type="datetime"]')).to_be_in_viewport()
    assert await root.evaluate("panel => panel.scrollWidth <= panel.clientWidth + 1")
    await component_doc.step(
        "Найдите срок под приоритетом",
        page=ui_kit_page.page,
        label_en="Find the due date below the priority",
        screenshot_name="linked-task-due-date",
        full_page=False,
        focus=root,
    )
