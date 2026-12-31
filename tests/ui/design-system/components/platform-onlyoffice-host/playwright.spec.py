"""Playwright L2 visual documentation for platform-onlyoffice-host."""

from __future__ import annotations

import pytest
from playwright.async_api import Page, expect

from tests.ui.design_system_doc import ComponentDocRecorder
from tests.ui.e2e.office_e2e_helpers import (
    office_api_create_catalog,
    office_api_create_empty_document,
    office_e2e_expect_editor_loaded,
    office_e2e_open_with_namespace,
)
from tests.ui.harness import AppUI


@pytest.mark.ui_component(
    service="platform",
    tag="ui-kit",
    component="platform-onlyoffice-host",
    variant="default",
    doc_slug="platform-onlyoffice-host",
    title="Офисный редактор",
    title_en="Office editor",
    description="Документ открывается во встроенном редакторе ONLYOFFICE.",
    description_en="Documents open in the embedded ONLYOFFICE editor.",
)
@pytest.mark.asyncio
async def test_platform_onlyoffice_host_default_gallery(
    ui_page_system: Page,
    office_ui: AppUI,
    auth_token_system: str,
    unique_id: str,
    frontend_di,
    component_doc: ComponentDocRecorder,
) -> None:
    # Без документа хост не создаёт iframe. Показываем редактор в его рабочем окружении.
    page = ui_page_system
    namespace = await office_e2e_open_with_namespace(office_ui, page, unique_id, suffix="kit", di=frontend_di)
    catalog = await office_api_create_catalog(office_ui.origin, auth_token_system, unique_id, namespace=namespace)
    file_id = await office_api_create_empty_document(
        office_ui.origin, auth_token_system, namespace=namespace, catalog_id=catalog, title="План встречи",
    )
    await page.goto(f"{office_ui.origin}/documents/edit/{file_id}", wait_until="domcontentloaded")
    await office_e2e_expect_editor_loaded(page)
    root = page.locator("platform-onlyoffice-host")
    await expect(root).to_be_visible()
    await component_doc.step(
        "Офисный редактор",
        page=page,
        label_en="Office editor",
        screenshot_name="default-visible",
        focus=None,
    )
    await component_doc.step(
        "Найдите панель редактирования над листом",
        page=page,
        label_en="Locate the editing toolbar above the page",
        screenshot_name="default-verified",
        full_page=False,
        focus=root,
    )
