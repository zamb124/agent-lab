"""Playwright L2 visual documentation for platform-work-item-picker."""

from __future__ import annotations

import pytest
from playwright.async_api import Page, expect

from core.types import parse_json_object
from tests.ui.design_system_doc import ComponentDocRecorder
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_delete_flow,
    flows_chat_wait_ready,
    flows_doc_flow_id,
    flows_open_chat_page,
)
from tests.ui.e2e.worktracker_e2e_helpers import WORKTRACKER_API_PREFIX, task_picker_button
from tests.ui.harness import AppUI


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-work-item-picker",
    variant="default",
    doc_slug="platform-work-item-picker",
    title="Выбор своей задачи",
    title_en="Choose your task",
    description="Найдите созданную вами задачу по заголовку и дате.",
    description_en="Find a task you created by title and date.",
)
@pytest.mark.asyncio
@pytest.mark.no_test_doubles
@pytest.mark.no_service_client_patch
@pytest.mark.e2e
@pytest.mark.timeout(120)
async def test_platform_work_item_picker_default_gallery(
    ui_page_system: Page,
    worktracker_ui: AppUI,
    flows_ui: AppUI,
    auth_token_system: str,
    unique_id: str,
    component_doc: ComponentDocRecorder,
) -> None:
    page = ui_page_system
    title = "Повторная оплата доставки"
    task = await page.request.post(
        worktracker_ui.origin + WORKTRACKER_API_PREFIX + "/work-items", data={"title": title},
    )
    assert task.ok, task.status
    wid = parse_json_object(await task.body())["work_item_id"]
    assert isinstance(wid, str)
    flow_id = flows_doc_flow_id("picker", unique_id)
    installed = await page.request.post(
        f"{flows_ui.origin}/flows/api/v1/flows/{flow_id}/reload-from-bundle",
        data={"bundle_id": "return_support", "name": "Поддержка по возвратам"},
    )
    assert installed.ok, installed.status
    try:
        await flows_open_chat_page(page, flows_ui, flow_id)
        await flows_chat_wait_ready(page)
        await page.get_by_role("button", name="Выбрать задачу", exact=True).click()
        root = page.locator("platform-work-item-picker")
        row = task_picker_button(root, title).first
        await expect(row).to_be_visible(timeout=20_000)
        chosen = root.locator("platform-work-item-row").filter(has_text=title).first
        await expect(chosen.locator("time")).to_be_visible()
        await component_doc.step(
            "Выбор своей задачи", page=page, label_en="Choose your task",
            screenshot_name="default-visible", focus=None,
        )
        await row.focus()
        await expect(row).to_be_focused()
        await component_doc.step(
            "Выберите строку клавишей Enter", page=page, label_en="Press Enter to select a row",
            screenshot_name="default-verified", full_page=False, focus=root,
        )
        completed = await page.request.post(
            worktracker_ui.origin + WORKTRACKER_API_PREFIX + f"/work-items/{wid}/complete",
            data={"resolution_text": "Внутренняя запись"},
        )
        assert completed.ok
        await page.context.set_offline(True)
        try:
            await row.press("Enter")
            await expect(root.get_by_role("alert")).to_have_text("Не удалось загрузить задачи.")
            await expect(root.locator("platform-work-item-row")).to_have_count(0)
        finally:
            await page.context.set_offline(False)
        await root.get_by_role("button", name="Повторить", exact=True).click()
        card = root.locator("platform-work-item-row[snapshot]")
        await expect(card).to_contain_text("Готово")
        await expect(card).not_to_contain_text("Внутренняя запись")
        await expect(card.locator("a")).to_have_attribute("href", f"/worktracker/tasks/{wid}")
        await expect(root.get_by_role("heading", name="Статус вашей задачи")).to_be_focused()
        await component_doc.step(
            "Статус задачи после восстановления связи", page=page,
            label_en="Task status after reconnecting", screenshot_name="default-status", full_page=False, focus=root,
        )
        await root.get_by_role("button", name="Выбрать другую").click()
        await expect(row).to_be_visible()
        await expect(chosen).to_contain_text("Готово")
    finally:
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)
