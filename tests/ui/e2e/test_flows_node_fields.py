"""Вложения и числовые поля в настоящей боковой панели ноды."""

from pathlib import Path

import pytest
from playwright.async_api import Error, Page, expect

from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_create_flow,
    flows_api_delete_flow,
    flows_doc_flow_id,
    flows_graph_payload,
    flows_open_editor,
    flows_open_node_editor,
)
from tests.ui.harness import AppUI

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.e2e,
    pytest.mark.no_test_doubles,
    pytest.mark.no_service_client_patch,
    pytest.mark.real_taskiq,
    pytest.mark.timeout(120),
]


async def test_node_fields(
    flows_ui: AppUI, ui_page_system: Page, unique_id: str, auth_token_system: str, tmp_path: Path,
) -> None:
    page = ui_page_system
    flow_id = flows_doc_flow_id("fields", unique_id)
    _ = await page.add_init_script("localStorage.setItem('platform:core:locale','ru');")
    errors: list[Error] = []

    def on_error(error: Error) -> None:
        errors.append(error)

    _ = page.on("pageerror", on_error)
    _ = await flows_api_create_flow(
        flows_ui.origin, auth_token_system, flows_graph_payload(flow_id, name="Анализ отчёта"),
    )
    try:
        await page.set_viewport_size({"width": 1080, "height": 970})
        await flows_open_editor(page, flows_ui, flow_id, layout="canvas")
        panel = await flows_open_node_editor(page, "start")
        root = panel.locator("flows-base-node-editor")
        picker = root.locator(".field-pill-file-picker button")
        numbers = root.locator(".field-pill-number-input")
        await expect(picker).to_be_visible()
        await expect(picker).to_have_accessible_name("Прикрепить файл")
        await expect(picker).to_have_text("")
        await expect(numbers).to_have_count(2)
        await numbers.last.scroll_into_view_if_needed()
        sidebar = root.locator(".panel-sidebar")
        _ = await sidebar.screenshot(path=tmp_path / "fields-empty.png")
        attachment = tmp_path / "План развития розничной сети на первый квартал 2027 года.txt"
        _ = attachment.write_text("Открыть две точки в Казани.", encoding="utf-8")
        name = root.locator(".field-pill-file-ref-name")
        for trigger in ("Enter", "Space", "click"):
            async with page.expect_file_chooser(timeout=5000) as selection:
                if trigger == "click":
                    await picker.click()
                else:
                    await picker.press(trigger)
            await (await selection.value).set_files(attachment)
            await expect(name).to_have_text(attachment.name, timeout=15_000)
            await expect(root.locator(".field-pill-file-ref-open")).to_have_attribute("title", attachment.name)
            assert await name.evaluate("el => el.clientWidth > 0 && el.scrollWidth > el.clientWidth")
            assert await sidebar.evaluate("el => el.scrollWidth <= el.clientWidth")
            if trigger == "click":
                await numbers.first.fill("15")
                await root.locator(".field-pill-number-spin-btn-up").first.click()
                await expect(numbers.first).to_have_value("16")
                await root.locator(".field-pill-number-spin-btn-down").first.click()
                await expect(numbers.first).to_have_value("15")
                await numbers.first.press("ArrowUp")
                await expect(numbers.first).to_have_value("16")
                await numbers.first.press("ArrowDown")
                await expect(numbers.first).to_have_value("15")
                await numbers.last.fill("3")
                await page.mouse.move(1000, 550)
                _ = await sidebar.screenshot(path=tmp_path / "fields-file.png")
            await root.locator(".field-pill-file-ref-row platform-button button").click()
            await expect(name).to_have_count(0)
        assert not errors, [str(error) for error in errors]
    finally:
        page.remove_listener("pageerror", on_error)
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)
