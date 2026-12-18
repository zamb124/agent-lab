"""Same-named uploads must keep their Documents identity across chat reloads."""

from pathlib import Path

import pytest
from playwright.async_api import Page, expect

from core.files.models import FileRecord
from core.types import require_json_object
from tests.ui.e2e.flows_e2e_helpers import (
    flows_api_delete_flow,
    flows_chat_click_clear,
    flows_chat_wait_ready,
    flows_doc_flow_id,
    flows_open_chat_page,
    flows_upload_policy,
)
from tests.ui.harness import AppUI

pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.e2e,
    pytest.mark.no_test_doubles,
    pytest.mark.no_service_client_patch,
    pytest.mark.real_taskiq,
    pytest.mark.timeout(180),
]


@pytest.mark.usefixtures("sandbox_services", "taskiq_worker")
async def test_same_filename_in_two_sessions(
    flows_ui: AppUI, ui_page_system: Page, unique_id: str, auth_token_system: str, tmp_path: Path
) -> None:
    page = ui_page_system
    flow_id = flows_doc_flow_id("sessions", unique_id)
    installed = await page.request.post(
        f"{flows_ui.origin}/flows/api/v1/flows/{flow_id}/reload-from-bundle",
        data={"bundle_id": "policy_reader", "name": flow_id},
    )
    assert installed.ok, installed.status
    chat = page.locator("flows-chat-page platform-flow-ui")
    matches = page.locator(".task-feed .fu-alert")
    card = page.locator(".cards a.fu-file")
    document = tmp_path / "Правила.docx"

    async def upload_and_reopen(days: int) -> tuple[str, str, str]:
        clause = f"Срок возврата товара — {days} дней со дня покупки."
        await flows_upload_policy(page, document, days)
        payload = document.read_bytes()
        await expect(matches).to_have_count(1, timeout=30_000)
        await expect(matches).to_contain_text(clause)
        await expect(card).to_have_count(1)
        file_id = await card.get_attribute("data-file-id")
        context_id = await chat.get_attribute("context-id")
        assert file_id and context_id
        _ = await page.reload()
        await flows_chat_wait_ready(page)
        await expect(chat).to_have_attribute("context-id", context_id)
        await expect(matches).to_have_count(1, timeout=25_000)
        await expect(matches).to_contain_text(clause)
        await expect(card).to_have_attribute("data-file-id", file_id)
        record = await FileRecord.get(file_id)
        assert record and record.catalog_id and record.original_name == document.name
        assert record.source_kind == "flow_session"
        ref = require_json_object(record.metadata["source_ref"], "source")
        assert ref["session_id"] == f"{flow_id}:{context_id}" and ref["flow_id"] == flow_id
        original = await page.request.get(f"{flows_ui.origin}/flows/api/v1/files/download/{file_id}")
        assert original.ok and await original.body() == payload
        return context_id, record.catalog_id, file_id

    try:
        await flows_open_chat_page(page, flows_ui, flow_id)
        await flows_chat_wait_ready(page)
        first = await upload_and_reopen(14)
        await flows_chat_click_clear(page)
        await expect(matches).to_have_count(0, timeout=30_000)
        await flows_chat_wait_ready(page)
        first_payload = document.read_bytes()
        second = await upload_and_reopen(30)
        assert all(left != right for left, right in zip(first, second, strict=True))
        previous = await page.request.get(f"{flows_ui.origin}/flows/api/v1/files/download/{first[2]}")
        assert previous.ok and await previous.body() == first_payload
    finally:
        _ = await page.screenshot(path=tmp_path / "session-files.png")
        await flows_api_delete_flow(flows_ui.origin, auth_token_system, flow_id)
