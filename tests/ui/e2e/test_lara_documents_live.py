"""Lara commands and authenticated live views in Documents."""

import pytest
from httpx2 import AsyncClient
from playwright.async_api import expect

from core.documents.catalog import DocumentCatalog
from core.types import JsonObject
from tests.ui.e2e.flows_e2e_helpers import open_current_lara_chat
from tests.ui.e2e.lara_e2e_helpers import LaraChat
from tests.ui.e2e.lara_e2e_helpers import chat as chat
from tests.ui.e2e.office_e2e_helpers import (
    office_e2e_catalog_context_action,
    office_e2e_catalog_row,
    office_e2e_click_modal_button,
    office_e2e_open,
)
from tests.ui.e2e_worker import ui_e2e_company_id
from tests.ui.harness import AppUI

pytestmark = [pytest.mark.asyncio, pytest.mark.e2e, pytest.mark.timeout(240),
              pytest.mark.usefixtures("taskiq_worker", "flows_service")]

_CATALOG = ("documents-platform", "documents-catalog", "document-workspace")


async def test_lara_folder_live(
    chat: LaraChat, unique_id: str, office_ui: AppUI, office_client_http: AsyncClient, auth_headers_system: dict[str, str],
) -> None:
    page = chat.page
    original, rename = f"Планы {unique_id[:6]}", f"Решения {unique_id[:6]}"
    await office_e2e_open(office_ui, page)
    await open_current_lara_chat(page)
    other = await page.context.new_page()
    try:
        async def unchanged(tool: str) -> None:
            if tool == "documents_create_catalog":
                await expect(office_e2e_catalog_row(page, original)).to_have_count(0)
            else:
                current = await DocumentCatalog.catalog_in_namespace(key, ui_e2e_company_id(), "default")
                assert current and current.title == previous and current.rag_index_enabled == active
                await expect(office_e2e_catalog_row(page, previous)).to_be_visible()
                await expect(office_e2e_catalog_row(page, previous).locator(".rag-badge")).to_have_count(int(active))

        chat.before_accept = unchanged
        result = await chat(
            _CATALOG, f"Создай закрытую папку «{original}».", "Папка создана.",
            documents_create_catalog={"title": original, "company_visible": False},
        )
        key = str(result["documents_create_catalog"]["catalog_id"])
        ref: JsonObject = {"catalog_id": key}
        selector = f'.files-area [item-key="catalog:{key}"]'

        async def verify(title: str, indexed: bool, stage: str) -> None:
            row = page.locator(selector)
            await expect(row).to_have_count(1, timeout=12_000)
            await expect(row).to_contain_text(title)
            await expect(row).to_have_attribute("data-remote-change", "")
            await expect(row.locator(".file-entry")).to_have_css("outline-style", "solid")
            await expect(row).to_be_in_viewport()
            await expect(office_e2e_catalog_row(page, title).locator(".rag-badge")).to_have_count(int(indexed))
            _ = await page.screenshot(path=chat.folder / f"graph-folder-{stage}.png", animations="disabled")
            current = await DocumentCatalog.catalog_in_namespace(key, ui_e2e_company_id(), "default")
            assert current and current.title == title and current.rag_index_enabled == indexed
            await office_e2e_open(office_ui, other)
            await expect(other.locator(selector)).to_contain_text(title)
            await expect(office_e2e_catalog_row(other, title).locator(".rag-badge")).to_have_count(int(indexed))
            assert await other.locator(selector).get_attribute("data-remote-change") is None
            _ = await other.screenshot(path=chat.folder / f"graph-folder-{stage}-saved.png", animations="disabled")

        await verify(original, False, "created")
        active = False
        for previous, name, stage in ((original, rename, "renamed"), (rename, original, "returned")):
            _ = await chat(
                _CATALOG, f"Переименуй папку «{previous}» в «{name}».", f"Теперь она называется «{name}».",
                documents_update_catalog={**ref, "title": name},
            )
            await expect(office_e2e_catalog_row(page, previous)).to_have_count(0)
            await verify(name, False, stage)
        previous = original
        for active, stage in ((False, "on"), (True, "off"), (False, "on-again"), (True, "off-again")):
            command = "Отключи" if active else "Включи"
            tool = "documents_catalog_rag_disable" if active else "documents_catalog_rag_enable"
            _ = await chat(
                _CATALOG, f"{command} индексацию папки «{original}».",
                "Индексация отключена." if active else "Индексация включена.", **{tool: ref},
            )
            await verify(original, not active, stage)
        chat.record_cycle("documents_update_catalog", "graph-folder-renamed", "graph-folder-returned", "graph-folder-returned-saved")
        chat.record_cycle("documents_catalog_rag_enable", "graph-folder-on", "graph-folder-off", "graph-folder-off-saved")
        chat.record_cycle("documents_catalog_rag_disable", "graph-folder-off", "graph-folder-on-again", "graph-folder-on-again-saved")

        # Only the empty folder created above may be removed.
        await office_e2e_catalog_context_action(other, original, "Удалить", "Delete")
        modal = other.locator("platform-confirm-modal")
        await expect(modal).to_contain_text(original)
        await office_e2e_click_modal_button(modal, "Удалить", "Delete")
        await expect(page.locator(selector)).to_have_count(0, timeout=12_000)
        await expect(office_e2e_catalog_row(page, original)).to_have_count(0)
        await office_e2e_open(office_ui, other)
        response = await office_client_http.get(f"/documents/api/v1/catalogs/{key}", headers=auth_headers_system)
        assert response.status_code in {403, 404}
        assert await DocumentCatalog.catalog_in_namespace(key, ui_e2e_company_id(), "default") is None
        await expect(other.locator(selector)).to_have_count(0)
        _ = await other.screenshot(path=chat.folder / "graph-folder-removed.png", animations="disabled")
    finally:
        await other.close()
