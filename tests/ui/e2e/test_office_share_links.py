"""E2E: публичные ссылки на каталог и документ Office."""

from __future__ import annotations

import re

import pytest
from playwright.async_api import Page, expect

from tests.ui.e2e.office_e2e_helpers import (
    office_api_create_catalog,
    office_api_upload_txt,
    office_e2e_catalog_context_action,
    office_e2e_open_with_namespace,
    office_e2e_select_catalog,
)
from tests.ui.harness import AppUI
from tests.ui.scenario_doc import ScenarioRecorder


@pytest.mark.scenario(
    service="office",
    tag="access",
    doc_slug="share-catalog-and-document",
    title="Office: доступ и публичная ссылка",
    title_en="Office: access and public link",
    description="**Для чего:** пройти маршрут «Office: доступ и публичная ссылка» и уверенно выполнить его в интерфейсе.\n\n**Какие проблемы решает:** инструкция показывает последовательность действий, назначение элементов и видимые признаки успешного выполнения.\n\n**Результат:** задача «Office: доступ и публичная ссылка» выполнена и подтверждена на итоговом экране.",
    description_en="**Purpose:** complete “Office: access and public link” confidently in the interface.\n\n**Problems solved:** this guide explains the action sequence, what each control does, and which visible state confirms success.\n\n**Result:** “Office: access and public link” is complete and confirmed on the final screen.",
)
@pytest.mark.asyncio
@pytest.mark.e2e
@pytest.mark.timeout(300)
async def test_office_share_catalog_and_document(
    scenario: ScenarioRecorder,
    office_ui: AppUI,
    ui_page_system: Page,
    unique_id: str,
    office_client_http,
    auth_headers_system,
    auth_token_system: str,
    frontend_di,
) -> None:
    catalog_title = f"share-{unique_id}"
    doc_title = f"PublicDoc {unique_id}"
    namespace = await office_e2e_open_with_namespace(
        office_ui, ui_page_system, unique_id, suffix="share", di=frontend_di
    )
    catalog_id = await office_api_create_catalog(
        office_ui.origin, auth_token_system, unique_id, namespace=namespace, title_prefix="share"
    )
    file_id = await office_api_upload_txt(
        office_client_http,
        auth_headers_system,
        namespace=namespace,
        catalog_id=catalog_id,
        title=doc_title,
    )
    await ui_page_system.reload(wait_until="domcontentloaded")
    await office_e2e_select_catalog(ui_page_system, catalog_title)
    await scenario.step(
        "Каталог с документом готов",
        ui_page_system,
        label_en="Catalog with document ready",
        screenshot_name="catalog-with-document-ready",
        details="Каталог с документом готов. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\nЭто обзорный кадр всего экрана, поэтому выделение отдельного элемента не используется.",
        details_en="Catalog with document ready. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\nThis is a full-screen overview, so no single control is highlighted.",
        focus=None,
    )
    await office_e2e_catalog_context_action(ui_page_system, catalog_title, "Доступ", "Access")
    access_modal = ui_page_system.locator("office-access-modal")
    await expect(access_modal).to_be_visible(timeout=30000)
    await scenario.step(
        "Модалка доступа к каталогу",
        ui_page_system,
        label_en="Catalog access modal",
        screenshot_name="catalog-access-modal",
        details="Модалка доступа к каталогу. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Catalog access modal. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=access_modal,
    )
    link_switch = (
        access_modal.locator(".switch-row")
        .filter(has_text=re.compile("Любой по ссылке|Anyone with the link"))
        .locator("platform-switch")
        .first
    )
    await expect(link_switch).to_be_visible(timeout=15000)
    switch_control = link_switch.get_by_role("switch")
    if await switch_control.get_attribute("aria-checked") != "true":
        await link_switch.click()
    rotate_btn = access_modal.get_by_role(
        "button", name=re.compile("Обновить ссылку|Rotate link")
    ).first
    await expect(rotate_btn).to_be_visible(timeout=15000)
    await access_modal.get_by_role("button", name=re.compile("Сохранить|Save")).click()
    await expect(access_modal).to_be_hidden(timeout=45000)
    await scenario.step(
        "Публичная ссылка включена",
        ui_page_system,
        label_en="Public link enabled",
        screenshot_name="public-link-enabled",
        details="Публичная ссылка включена. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Public link enabled. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=access_modal,
    )
    await office_e2e_catalog_context_action(ui_page_system, catalog_title, "Доступ", "Access")
    access_modal = ui_page_system.locator("office-access-modal")
    await expect(access_modal).to_be_visible(timeout=30000)
    rotate_btn = access_modal.get_by_role(
        "button", name=re.compile("Обновить ссылку|Rotate link")
    ).first
    await expect(rotate_btn).to_be_visible(timeout=30000)
    link_url = access_modal.locator(".link-url")
    for _attempt in range(3):
        await rotate_btn.click()
        try:
            await expect(link_url).to_be_visible(timeout=20000)
            break
        except AssertionError:
            if _attempt == 2:
                raise
            await ui_page_system.wait_for_timeout(500)
    await access_modal.get_by_role(
        "button", name=re.compile("Скопировать ссылку|Copy link|Copy share link")
    ).click()
    await scenario.step(
        "Ссылка скопирована",
        ui_page_system,
        label_en="Link copied",
        screenshot_name="link-copied",
        details="Ссылка скопирована. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Link copied. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=access_modal.get_by_role(
            "button", name=re.compile("Скопировать ссылку|Copy link|Copy share link")
        ),
    )
    await rotate_btn.click()
    await expect(access_modal.locator(".link-url")).to_be_visible(timeout=30000)
    await scenario.step(
        "Ссылка обновлена",
        ui_page_system,
        label_en="Link rotated",
        screenshot_name="link-rotated",
        details="Ссылка обновлена. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Link rotated. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=access_modal.locator(".link-url"),
    )
    link_switch = (
        access_modal.locator(".switch-row")
        .filter(has_text=re.compile("Любой по ссылке|Anyone with the link|ссылке", re.I))
        .locator("platform-switch")
        .first
    )
    await link_switch.get_by_role("switch").click()
    await access_modal.get_by_role("button", name=re.compile("Сохранить|Save")).click()
    await expect(access_modal).to_be_hidden(timeout=45000)
    await scenario.step(
        "Публичная ссылка отключена",
        ui_page_system,
        label_en="Public link disabled",
        screenshot_name="public-link-disabled",
        details="Публичная ссылка отключена. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.",
        details_en="Public link disabled. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.",
        focus=access_modal,
    )
    row = ui_page_system.locator("platform-file-row").filter(has_text=doc_title).first
    await row.locator("office-file-actions-menu button.trigger").click()
    await ui_page_system.locator("office-file-actions-menu .item").filter(has_text="Доступ").click()
    doc_access = ui_page_system.locator("office-access-modal")
    await expect(doc_access).to_be_visible(timeout=30000)
    await scenario.step(
        "Доступ к отдельному документу",
        ui_page_system,
        label_en="Document-level access",
        screenshot_name="document-level-access",
        details="Доступ к отдельному документу. Выполните действие на показанном экране. Проверьте видимое изменение интерфейса, чтобы убедиться, что этап завершён и можно продолжать маршрут.\n\n**Демонстрация результата.** Итоговый экран показывает пользовательский результат и подтверждает успешное завершение задачи.\n\n**Итог.** Вы умеете повторить маршрут и проверить результат в интерфейсе.",
        details_en="Document-level access. Complete the action on the shown screen. Verify the visible interface change to confirm that this stage is complete before continuing.\n\n**Result demonstration.** The final screen shows the user-facing outcome and confirms that the task completed successfully.\n\n**Summary.** You can repeat the route and verify its result in the interface.",
        focus=None,
    )
    _ = file_id
