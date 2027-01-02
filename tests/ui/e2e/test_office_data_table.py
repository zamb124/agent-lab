"""E2E: Documents editor host for DataTable — types, edit, delete, CSV/xlsx."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from httpx2 import AsyncClient
from playwright.async_api import Page, expect

from apps.frontend.di import FrontendDi
from core.data_tables.import_tabular import parse_tabular_bytes
from core.types import parse_json_object, require_json_array
from tests.office.access_helpers import patch_access_members
from tests.ui.e2e.office_e2e_helpers import (
    office_e2e_expect_editor_loaded,
    office_e2e_namespace_headers,
    office_e2e_open_with_namespace,
)
from tests.ui.e2e.sync_e2e_helpers import sync_e2e_activate_namespace_for_next_load
from tests.ui.e2e_worker import ui_e2e_company_id
from tests.ui.harness import AppUI, ui_wait_ws_open
from tests.ui.personas import UiTestUser

_SQLITE_MAGIC = b"SQLite format 3"


@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(240)
async def test_office_data_table_host_edit_delete_and_tabular_export(
    office_ui: AppUI,
    ui_page_system: Page,
    ui_page_system_member: Page,
    ui_user_system_member: UiTestUser,
    tmp_path: Path,
    unique_id: str,
    office_client_http: AsyncClient,
    auth_headers_system: dict[str, str],
    frontend_di: FrontendDi,
) -> None:
    namespace = await office_e2e_open_with_namespace(
        office_ui, ui_page_system, unique_id, suffix="dtable", di=frontend_di
    )
    headers = office_e2e_namespace_headers(auth_headers_system, namespace)
    original_name = f"e2e-table-{unique_id}.sqlite"
    create_response = await office_client_http.post(
        "/documents/api/v1/data-tables",
        headers=headers,
        json={
            "original_name": original_name,
            "scope": "office_document",
            "namespace": namespace,
            "tables": [
                {
                    "name": "leads",
                    "columns": [
                        {"name": "title", "column_type": "text"},
                        {"name": "score", "column_type": "integer"},
                    ],
                }
            ],
        },
    )
    assert create_response.status_code == 200, create_response.text
    file_id = parse_json_object(create_response.content)["file_id"]
    assert isinstance(file_id, str)
    insert_response = await office_client_http.post(
        f"/documents/api/v1/data-tables/{file_id}/tables/leads/rows",
        headers=headers,
        json={"rows": [{"title": "Ada", "score": 10}]},
    )
    assert insert_response.status_code == 200, insert_response.text
    _ = await ui_page_system.goto(
        f"{office_ui.origin}/documents/edit/{file_id}", wait_until="domcontentloaded"
    )
    await office_e2e_expect_editor_loaded(ui_page_system)
    host = ui_page_system.locator("platform-data-table-host").first
    await expect(host).to_be_visible(timeout=60000)
    await expect(host.locator("td.cell-editable").first).to_be_visible(timeout=30000)
    await expect(host.get_by_role("button", name="Скачать CSV")).to_be_visible()
    await expect(host.get_by_role("button", name="Скачать Excel")).to_be_visible()
    await expect(host.get_by_role("button", name="Скачать", exact=True)).to_have_count(0)
    peer = ui_page_system_member
    assert ui_user_system_member.user_id
    access = f"/documents/api/v1/documents/{file_id}/access"
    _ = await patch_access_members(office_client_http, headers, resource_path=access,
                                   members=[{"user_id": ui_user_system_member.user_id, "relation": "viewer"}])
    await sync_e2e_activate_namespace_for_next_load(peer, namespace, company_id=ui_e2e_company_id())
    _ = await peer.goto(ui_page_system.url, wait_until="domcontentloaded")
    await ui_wait_ws_open(peer)
    peer_grid = peer.locator("platform-data-table-host")
    peer_cell = peer_grid.locator("tbody td").nth(1)
    await expect(peer_cell).to_have_text("Ada", timeout=20_000)
    await expect(peer_grid.locator("td.cell-editable")).to_have_count(0)
    await expect(peer_grid.get_by_role("button", name="Новая строка")).to_have_count(0)
    await expect(peer_cell).not_to_have_attribute("data-remote-change", "")
    title_cell = host.locator("td.cell-editable").first
    async with ui_page_system.expect_response(
        lambda response: (
            "/rows/" in response.url and response.request.method == "PATCH" and response.ok
        )
    ) as ui_page_system_response:
        await title_cell.click()
        editor = host.locator("input[data-canon='inline-edit']")
        await expect(editor).to_be_visible(timeout=5000)
        await editor.fill("Grace")
        await editor.press("Enter")
    assert (await ui_page_system_response.value).request.headers.get("x-platform-namespace") == namespace
    await expect(peer_cell).to_have_text("Grace", timeout=15_000)
    await expect(peer_cell).to_have_attribute("data-remote-change", "")
    await expect(peer_cell).to_be_in_viewport()
    await expect(peer_grid.locator("tbody td").nth(2)).not_to_have_attribute("data-remote-change", "")
    _ = await peer.screenshot(path=tmp_path / "graph-table-peer.png", animations="disabled")
    _ = await peer.reload()
    await expect(peer_cell).to_have_text("Grace", timeout=15_000)
    await expect(peer_cell).not_to_have_attribute("data-remote-change", "")
    _ = await peer.screenshot(path=tmp_path / "graph-table-peer-saved.png", animations="disabled")
    _ = await patch_access_members(office_client_http, headers, resource_path=access, members=[])
    page_after_edit = await office_client_http.get(
        f"/documents/api/v1/data-tables/{file_id}/tables/leads/rows",
        headers=headers,
        params={"limit": 50},
    )
    assert page_after_edit.status_code == 200, page_after_edit.text
    assert page_after_edit.json()["items"][0]["values"]["title"] == "Grace"
    assert page_after_edit.json()["items"][0]["values"]["score"] == 10
    score_cell = host.locator("td.cell-editable").nth(1)
    await score_cell.click()
    score_editor = host.locator("input[data-canon='inline-edit']")
    await expect(score_editor).to_be_visible(timeout=5000)
    await score_editor.fill("nope")
    await score_editor.press("Enter")
    await expect(host.locator("p.form-error.banner")).to_be_visible(timeout=10000)
    rejected_page = await office_client_http.get(
        f"/documents/api/v1/data-tables/{file_id}/tables/leads/rows",
        headers=headers,
        params={"limit": 50},
    )
    assert rejected_page.json()["items"][0]["values"]["score"] == 10
    async with ui_page_system.expect_download() as csv_download:
        await host.get_by_role("button", name="Скачать CSV").click()
    csv_file = await csv_download.value
    assert csv_file.suggested_filename.endswith(".csv")
    assert not csv_file.suggested_filename.endswith(".sqlite")
    csv_path = tmp_path / "leads.csv"
    await csv_file.save_as(csv_path)
    csv_bytes = csv_path.read_bytes()
    assert not csv_bytes.startswith(_SQLITE_MAGIC)
    csv_columns, csv_rows = parse_tabular_bytes(csv_bytes, source_format="csv")
    assert [column.name for column in csv_columns] == ["title", "score"]
    assert csv_rows[0]["title"] == "Grace"
    async with ui_page_system.expect_download() as xlsx_download:
        await host.get_by_role("button", name="Скачать Excel").click()
    xlsx_file = await xlsx_download.value
    assert xlsx_file.suggested_filename.endswith(".xlsx")
    assert not xlsx_file.suggested_filename.endswith(".sqlite")
    xlsx_path = tmp_path / "leads.xlsx"
    await xlsx_file.save_as(xlsx_path)
    xlsx_bytes = xlsx_path.read_bytes()
    assert xlsx_bytes.startswith(b"PK")
    assert _SQLITE_MAGIC not in xlsx_bytes[:64]
    xlsx_columns, xlsx_rows = parse_tabular_bytes(xlsx_bytes, source_format="xlsx")
    assert [column.name for column in xlsx_columns] == ["title", "score"]
    assert xlsx_rows[0]["title"] == "Grace"
    async with ui_page_system.expect_response(
        lambda response: (
            response.request.method == "POST"
            and response.url.rstrip("/").endswith("/rows")
            and response.ok
        )
    ):
        await host.get_by_role("button", name="Новая строка").click()
    await expect(host.locator("tbody tr")).to_have_count(2, timeout=15000)
    await host.get_by_role("button", name="Удалить строку").last.click()
    confirm = ui_page_system.locator("platform-confirm-modal")
    await expect(confirm).to_be_visible(timeout=15000)
    await confirm.get_by_role("button", name="Удалить строку").click()
    await expect(confirm).to_be_hidden(timeout=30000)
    await expect(host.locator("tbody tr")).to_have_count(1, timeout=15000)
    leftover = await office_client_http.get(
        f"/documents/api/v1/data-tables/{file_id}/tables/leads/rows",
        headers=headers,
        params={"limit": 50},
    )
    assert leftover.status_code == 200, leftover.text
    leftover_items = require_json_array(parse_json_object(leftover.content)["items"])
    assert len(leftover_items) == 1
    assert isinstance(leftover_items[0], dict)
    assert leftover_items[0]["values"] == {"title": "Grace", "score": 10}
    await expect(
        ui_page_system.get_by_role("button", name=re.compile("sqlite", re.I))
    ).to_have_count(0)
